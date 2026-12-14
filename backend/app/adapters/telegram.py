"""
Telegram long-polling adapter (M7).
Rules from AGENTS.md:
- Rule 19: Long-polling ONLY. No webhook, no setWebhook, no public IP.
- Rule 5: SOS keywords handled BEFORE any LLM call.
- Rule 18: No LLM in lost-and-found or SOS flows; strip digits before LLM.
- Rule 6: Lite mode <= 200 chars, plain text, no buttons.
- Rule 3: Consent before subscription.
- Rule 20: No face recognition / biometrics.

Run as a background asyncio task started in FastAPI lifespan.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional

from app.chat import service
from app.chat.sessions import session_store
from app.privacy import anon

logger = logging.getLogger(__name__)

# Shared bounded session store (chat_id -> dict)
_tg_sessions = session_store
_telegram_application = None


def _log_incoming(chat_id: str, intent: str, language: str) -> None:
    logger.info("Telegram incoming chat=%s intent=%s lang=%s", anon(chat_id), intent, language)


async def send_text(chat_id: str, text: str) -> bool:
    """Send a plain-text Telegram message; no-op when Telegram is disabled."""
    if _telegram_application is None:
        return False
    try:
        await asyncio.wait_for(
            _telegram_application.bot.send_message(chat_id=chat_id, text=text),
            timeout=4,
        )
        return True
    except Exception:
        logger.warning("Telegram send_text failed for chat=%s", anon(chat_id))
        return False


async def _process_sos(chat_id: str, lat: float, lon: float, language: str, lite_mode: bool) -> str:
    """Create incident in DB, emit SSE, and return nearest emergency facility details."""
    from app.database import AsyncSessionLocal
    from app.routers.sos import _handle_sos

    try:
        async with AsyncSessionLocal() as db_session:
            resp = await _handle_sos(chat_id, lat, lon, language, lite_mode, db_session)
            return resp.text
    except Exception as exc:
        logger.error(f"Error handling Telegram SOS in DB: {exc}")
        import json
        import pathlib
        from app.chat import templates
        from app.sos import EMERGENCY_FACILITY_TYPES, find_nearest_facility, haversine_km

        fac_path = pathlib.Path(__file__).parent.parent.parent.parent / "data" / "facilities.json"
        facilities = []
        if fac_path.exists():
            raw = json.loads(fac_path.read_text(encoding="utf-8"))
            facilities = raw.get("facilities", [])
        nearest = find_nearest_facility(lat, lon, facilities, types=EMERGENCY_FACILITY_TYPES)
        if nearest:
            dist = haversine_km(lat, lon, nearest["lat"], nearest["lon"])
            if lite_mode:
                return templates.sos_reply_lite(nearest["name"], dist, nearest.get("type"))
            maps_link = f"https://maps.google.com/?q={nearest['lat']},{nearest['lon']}"
            if language == "hi":
                return templates.sos_reply_hi(
                    nearest["name"], dist, maps_link, facility_type=nearest.get("type")
                )
            return templates.sos_reply_en(
                nearest["name"], dist, maps_link, facility_type=nearest.get("type")
            )
        return "Could not record your SOS. Call 112 (police) or 108 (ambulance) now."


async def notify_lost_found_subscribers(db, report_type: str) -> None:
    """Send a generic notice to Telegram chats with explicit alert consent."""
    if _telegram_application is None:
        return

    from sqlalchemy import select
    from app.models import LostFoundSubscription

    result = await db.execute(select(LostFoundSubscription))
    subscribers = result.scalars().all()
    if report_type == "lost":
        messages = {
            "en": "A new missing-person report was added. Check with an official help point; do not share personal details in public chats.",
            "hi": "एक नई गुमशुदगी रिपोर्ट दर्ज हुई है। आधिकारिक सहायता केंद्र से संपर्क करें; निजी जानकारी सार्वजनिक चैट में साझा न करें।",
        }
    else:
        messages = {
            "en": "A new found-person report was added. Check with an official help point; do not share personal details in public chats.",
            "hi": "मिले हुए व्यक्ति की नई रिपोर्ट दर्ज हुई है। आधिकारिक सहायता केंद्र से संपर्क करें; निजी जानकारी सार्वजनिक चैट में साझा न करें।",
        }

    async def send_one(subscriber):
        language = subscriber.language if subscriber.language in messages else "en"
        try:
            await asyncio.wait_for(
                _telegram_application.bot.send_message(
                    chat_id=subscriber.chat_id,
                    text=messages[language],
                ),
                timeout=4,
            )
        except Exception:
            logger.warning("Lost-and-found notice failed for an opted-in Telegram chat")

    await asyncio.gather(*(send_one(subscriber) for subscriber in subscribers))


def _build_keyboard(language: str, lite_mode: bool = False):
    """Build a language-specific ReplyKeyboardMarkup for Telegram."""
    if lite_mode:
        from telegram import ReplyKeyboardRemove
        return ReplyKeyboardRemove()

    from telegram import KeyboardButton, ReplyKeyboardMarkup

    if language == "hi":
        return ReplyKeyboardMarkup(
            [
                ["घाटों पर भीड़ स्थिति", "स्नान ई-पास प्राप्त करें"],
                ["चिकित्सा व पेयजल सुविधाएं", "सुरक्षित वैकल्पिक मार्ग"],
                ["लाइव डैशबोर्ड व मैप", "भाषा बदलें (Language)"],
                [KeyboardButton("आपातकाल SOS (लोकेशन भेजें)", request_location=True)],
            ],
            resize_keyboard=True,
            is_persistent=True,
        )
    elif language == "bn":
        return ReplyKeyboardMarkup(
            [
                ["ঘাটের ভিড় অবস্থা", "বিনামূল্যে স্নান পাস"],
                ["চিকিৎসা ও পানীয় জল", "বিকল্প নিরাপদ রুট"],
                ["লাইভ ড্যাশবোর্ড ও ম্যাপ", "ভাষা পরিবর্তন (Language)"],
                [KeyboardButton("জরুরি SOS (লোকেশন পাঠান)", request_location=True)],
            ],
            resize_keyboard=True,
            is_persistent=True,
        )
    elif language == "mr":
        return ReplyKeyboardMarkup(
            [
                ["घाटावरील गर्दी स्थिती", "मोफत स्नान ई-पास"],
                ["वैद्यकीय व पाणी सुविधा", "पर्यायी सुरक्षित मार्ग"],
                ["थेट डॅशबोर्ड व नकाशा", "भाषा बदला (Language)"],
                [KeyboardButton("आपत्कालीन SOS (लोकेशन पाठवा)", request_location=True)],
            ],
            resize_keyboard=True,
            is_persistent=True,
        )
    elif language == "gu":
        return ReplyKeyboardMarkup(
            [
                ["ઘાટ પર ભીડ તપાસો", "મફત સ્નાન ઇ-પાસ"],
                ["તબીબી અને પાણી સુવિધા", "વૈકલ્પિક સુરક્ષિત રસ્તો"],
                ["લાઈવ ડેશબોર્ડ અને નકશો", "ભાષા બદલો (Language)"],
                [KeyboardButton("કટોકટી SOS (લોકેશન મોકલો)", request_location=True)],
            ],
            resize_keyboard=True,
            is_persistent=True,
        )
    elif language == "te":
        return ReplyKeyboardMarkup(
            [
                ["ఘాట్ రద్దీ వివరాలు", "ఉచిత స్నాన ఈ-పాస్"],
                ["వైద్యం & మంచినీరు", "సురక్షిత ప్రత్యామ్నాయం"],
                ["లైవ్ డాష్‌బోర్డ్ & మ్యాప్", "భాష మార్చండి (Language)"],
                [KeyboardButton("అత్యవసర SOS (లొకేషన్ షేర్ చేయండి)", request_location=True)],
            ],
            resize_keyboard=True,
            is_persistent=True,
        )
    elif language == "ta":
        return ReplyKeyboardMarkup(
            [
                ["படித்துறை கூட்டம்", "இலவச நீராடல் பாஸ்"],
                ["மருத்துவம் & குடிநீர்", "மாற்றுப் பாதை"],
                ["நேரலை டாஷ்போர்டு", "மொழி மாற்றவும் (Language)"],
                [KeyboardButton("அவசர உதவி SOS (இருப்பிடம்)", request_location=True)],
            ],
            resize_keyboard=True,
            is_persistent=True,
        )
    else:
        return ReplyKeyboardMarkup(
            [
                ["Ghat Crowd Status", "Get Snan Pass"],
                ["Facilities & Medical", "Safe Divert Route"],
                ["Live Map & Dashboard", "Change Language"],
                [KeyboardButton("Emergency SOS (Send Location)", request_location=True)],
            ],
            resize_keyboard=True,
            is_persistent=True,
        )


def _build_lang_keyboard():
    """Keyboard for selecting language."""
    from telegram import ReplyKeyboardMarkup
    return ReplyKeyboardMarkup(
        [
            ["English", "हिन्दी (Hindi)"],
            ["বাংলা (Bengali)", "मराठी (Marathi)"],
            ["ગુજરાતી (Gujarati)", "తెలుగు (Telugu)"],
            ["தமிழ் (Tamil)", "Main Menu"],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def _build_website_keyboard(language: str):
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from app.config import is_public_url, normalize_dashboard_url, settings

    dash_url = normalize_dashboard_url(settings.dashboard_url)
    if not is_public_url(dash_url):
        # Telegram Bot API rejects localhost/loopback URLs in InlineKeyboardButton(url=...).
        return None
    titles = {
        "hi": "लाइव डैशबोर्ड व मैप खोलें ↗",
        "bn": "লাইভ ড্যাশবোর্ড খুলুন ↗",
        "mr": "थेट डॅशबोर्ड उघडा ↗",
        "gu": "લાઈવ ડેશબોર્ડ ખોલો ↗",
        "te": "లైవ్ డాష్‌బోర్డ్ తెరవండి ↗",
        "ta": "நேரலை டாஷ்போர்டு திறக்க ↗",
    }
    btn_title = titles.get(language, "Open Live Safety Dashboard ↗")
    return InlineKeyboardMarkup([[InlineKeyboardButton(text=btn_title, url=dash_url)]])


# ── Main polling loop ─────────────────────────────────────────────────────────

async def run_polling() -> None:
    """Long-polling loop. Runs forever until cancelled."""
    global _telegram_application
    from app.config import settings
    token = os.getenv("TELEGRAM_BOT_TOKEN") or settings.telegram_bot_token
    if not token:
        logger.warning(
            "TELEGRAM_BOT_TOKEN not set — Telegram adapter disabled. "
            "Use the web ChatSim at /chat as fallback."
        )
        return

    try:
        from telegram import Update
        from telegram.ext import (
            Application,
            CommandHandler,
            ContextTypes,
            MessageHandler,
            filters,
        )
    except ImportError:
        logger.warning("python-telegram-bot not installed; Telegram adapter disabled.")
        return

    app = Application.builder().token(token).build()
    _telegram_application = app

    async def _send(
        update: Update,
        text: str,
        language: str = "en",
        lite_mode: bool = False,
        custom_keyboard=None,
    ) -> None:
        target = update.message or update.effective_message
        if not target:
            return

        reply_markup = None
        if not lite_mode:
            reply_markup = custom_keyboard or _build_keyboard(language, lite_mode=False)

        try:
            await target.reply_text(text, reply_markup=reply_markup)
        except Exception as exc:
            if custom_keyboard is not None and not lite_mode:
                logger.warning("Telegram custom keyboard send failed (%s); falling back to default keyboard", exc)
                try:
                    await target.reply_text(text, reply_markup=_build_keyboard(language, lite_mode=False))
                    return
                except Exception as fallback_exc:
                    logger.error(f"Telegram send error: {fallback_exc}")
                    return
            logger.error(f"Telegram send error: {exc}")

    async def _handle_incoming(
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
        override_text: Optional[str] = None,
    ) -> None:
        if not update.effective_chat:
            return

        chat_id = str(update.effective_chat.id)
        msg = update.message or update.effective_message
        if not msg and not override_text:
            return

        text = ""
        lat: Optional[float] = None
        lon: Optional[float] = None

        if override_text:
            text = override_text.strip()
        elif msg and msg.text:
            text = msg.text.strip()
        elif msg and msg.location:
            lat = msg.location.latitude
            lon = msg.location.longitude
            text = f"sos {lat},{lon}"

        if not text and lat is None:
            return

        from app.database import AsyncSessionLocal

        if text.strip().upper() == "CANCEL":
            from app.routers.sos import cancel_latest_open_incident

            session = session_store.get_or_create(chat_id)
            async with AsyncSessionLocal() as db:
                await cancel_latest_open_incident(chat_id, db)
            lang = str(session.get("language", "en"))
            lite = bool(session.get("lite", False))
            _log_incoming(chat_id, "sos_cancel", lang)
            await _send(update, "SOS cancelled", language=lang, lite_mode=lite)
            return

        try:
            async with AsyncSessionLocal() as db:
                reply = await service.handle_message(
                    chat_id=chat_id,
                    text=text,
                    lat=lat,
                    lon=lon,
                    channel="telegram",
                    db=db,
                )
        except Exception as exc:
            logger.error(f"Telegram handler DB error: {exc}")
            if lat is None or lon is None:
                lat, lon = service._extract_coords(text)
            if lat is not None and lon is not None:
                session = session_store.get_or_create(chat_id)
                fallback_text = await _process_sos(
                    chat_id,
                    lat,
                    lon,
                    session.get("language", "en"),
                    bool(session.get("lite", False)),
                )
                await _send(
                    update,
                    fallback_text,
                    language=session.get("language", "en"),
                    lite_mode=bool(session.get("lite", False)),
                )
                return
            raise

        _log_incoming(chat_id, reply.intent, reply.language)

        custom_kb = None
        if not reply.lite:
            if reply.intent == "language_picker":
                custom_kb = _build_lang_keyboard()
            elif reply.intent == "website":
                custom_kb = _build_website_keyboard(reply.language)

        await _send(
            update,
            reply.text,
            language=reply.language,
            lite_mode=reply.lite,
            custom_keyboard=custom_kb,
        )

    def _make_cmd_handler(override: str):
        async def _handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            await _handle_incoming(update, context, override_text=override)
        return _handler

    async def _error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        logger.error(f"Telegram error in handler: {context.error}", exc_info=context.error)

    command_overrides = {
        "start": "/start",
        "help": "/help",
        "menu": "/menu",
        "ticket": "/ticket",
        "pass": "/ticket",
        "snan": "/ticket",
        "facilities": "/facilities",
        "divert": "/divert",
        "crowd": "/crowd",
        "sos": "/sos",
        "website": "/website",
        "dashboard": "/website",
        "map": "/website",
        "portal": "/website",
        "app": "/website",
    }
    for cmd_name, override in command_overrides.items():
        app.add_handler(CommandHandler(cmd_name, _make_cmd_handler(override)))

    app.add_handler(MessageHandler(filters.LOCATION, _handle_incoming))
    app.add_handler(MessageHandler(filters.ALL, _handle_incoming))
    app.add_error_handler(_error_handler)

    logger.info("Telegram long-polling adapter starting...")
    try:
        await app.initialize()
        await app.start()
        await app.updater.start_polling(drop_pending_updates=False)
        await asyncio.Event().wait()
    except asyncio.CancelledError:
        logger.info("Telegram adapter stopping...")
    except Exception as exc:
        logger.error(f"Telegram polling error: {exc}", exc_info=True)
    finally:
        try:
            await app.updater.stop()
            await app.stop()
            await app.shutdown()
        except Exception as exc:
            logger.warning(f"Telegram shutdown error: {exc}")
