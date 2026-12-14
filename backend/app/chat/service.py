"""Unified chat brain shared by web (/chat) and Telegram adapters."""
from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import random
import re
from typing import Optional

from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat import intent as intent_module
from app.chat import templates
from app.chat.sessions import session_store
from app.config import normalize_dashboard_url, settings
from app.geo import zone_for_point
from app.models import Facility, LostFoundSubscription, Subscription, Zone
from app.sim import engine as sim_engine
from app.sos import haversine_km, is_sos

logger = logging.getLogger(__name__)

CONSENT_YES_WORDS = {"yes", "y", "ok", "haan", "ha", "हां", "हाँ"}

LANG_DETECT_MAP = {
    "english": "en", "angrezi": "en",
    "हिन्दी (hindi)": "hi", "hindi": "hi", "हिंदी": "hi", "हिन्दी": "hi",
    "বাংলা (bengali)": "bn", "bengali": "bn", "bangla": "bn", "বাংলা": "bn",
    "मराठी (marathi)": "mr", "marathi": "mr", "मराठी": "mr",
    "ગુજરાતી (gujarati)": "gu", "gujarati": "gu", "ગુજરાતી": "gu",
    "తెలుగు (telugu)": "te", "telugu": "te", "తెలుగు": "te",
    "தமிழ் (tamil)": "ta", "tamil": "ta", "தமிழ்": "ta",
}

LANGUAGE_NAMES = {
    "en": "English",
    "hi": "हिन्दी (Hindi)",
    "bn": "বাংলা (Bengali)",
    "mr": "मराठी (Marathi)",
    "gu": "ગુજરાતી (Gujarati)",
    "te": "తెలుగు (Telugu)",
    "ta": "தமிழ் (Tamil)",
}

_CMD_ALIASES = {
    "/website": "website",
    "/dashboard": "website",
    "/map": "website",
    "/portal": "website",
    "/app": "website",
    "/site": "website",
    "/ticket": "ticket",
    "/pass": "ticket",
    "/snan": "ticket",
    "/facilities": "facilities",
    "/divert": "divert",
    "/crowd": "crowd",
    "/sos": "sos",
    "/unsubscribe": "unsubscribe",
    "/stop": "unsubscribe",
}

_LANG_SWITCH_PHRASES = (
    "change language",
    "switch language",
    "select language",
    "bhasha badlo",
    "भाषा बदलें",
    "भाषा बदलो",
    "भाषा बदला",
    "ભાષા બદલો",
    "భాష మార్చండి",
    "மொழி மாற்றவும்",
    "ভাষা পরিবর্তন",
    "Language / भाषा",
)

_COORD_RE = re.compile(r"(-?\d{1,2}\.\d+)[,\s]+(-?\d{1,3}\.\d+)")


@dataclass
class Reply:
    text: str
    buttons: Optional[list[str]] = None
    intent: str = "menu"
    language: str = "en"
    lite: bool = False


def _format_reply(
    text: str,
    buttons: Optional[list[str]],
    intent: str,
    language: str,
    lite_mode: bool,
) -> Reply:
    if lite_mode:
        return Reply(
            text=templates.lite(text),
            buttons=None,
            intent=intent,
            language=language,
            lite=True,
        )
    return Reply(
        text=text,
        buttons=buttons,
        intent=intent,
        language=language,
        lite=False,
    )


async def _load_zone_names(db: AsyncSession, states: list) -> tuple[dict[str, str], list[str]]:
    zone_names_map: dict[str, str] = {}
    try:
        zones_result = await db.execute(select(Zone))
        zone_names_map = {z.id: z.name for z in zones_result.scalars().all()}
    except SQLAlchemyError:
        zone_names_map = {}

    if states:
        available = [
            zone_names_map.get(s.zone_id, s.zone_id.replace("-", " ").title())
            for s in states
        ]
    else:
        available = list(zone_names_map.values())
    return zone_names_map, available


async def _resolve_zone_id_by_coords(
    lat: Optional[float],
    lon: Optional[float],
    db: AsyncSession,
) -> Optional[str]:
    if lat is None or lon is None:
        return None
    zones = []
    try:
        zones = (await db.execute(select(Zone))).scalars().all()
    except SQLAlchemyError:
        zones = []
    if zones:
        matched = zone_for_point(lat, lon, zones)
        return matched.id if matched is not None else None
    if intent_module.ZONES_GEOJSON_PATH.exists():
        features = json.loads(intent_module.ZONES_GEOJSON_PATH.read_text(encoding="utf-8")).get("features", [])
        matched = zone_for_point(lat, lon, features)
        if isinstance(matched, dict) and isinstance(matched.get("properties"), dict):
            return matched["properties"].get("id")
    return None


def _unknown_zone_text(available_zone_names: list[str]) -> str:
    return f"I could not find that zone. Zones: {', '.join(available_zone_names)}"


def _detect_target_language(raw_text: str) -> Optional[str]:
    lower = raw_text.lower().strip()
    if lower == "/hi":
        return "hi"
    if lower == "/en":
        return "en"
    for trigger, code in LANG_DETECT_MAP.items():
        if lower == trigger:
            return code
        if trigger in lower and (
            "switch" in lower
            or "change" in lower
            or "language" in lower
            or "bhasha" in lower
            or "(" in lower
        ):
            return code
    return None


def _is_language_picker_request(raw_text: str) -> bool:
    lower = raw_text.lower().strip()
    return any(phrase.lower() in lower for phrase in _LANG_SWITCH_PHRASES)


def _extract_coords(text: str) -> tuple[Optional[float], Optional[float]]:
    match = _COORD_RE.search(text)
    if not match:
        return None, None
    lat_val, lon_val = float(match.group(1)), float(match.group(2))
    if -90.0 <= lat_val <= 90.0 and -180.0 <= lon_val <= 180.0:
        return lat_val, lon_val
    return None, None


async def _handle_sos_message(
    chat_id: str,
    text: str,
    lat: Optional[float],
    lon: Optional[float],
    channel: str,
    language: str,
    lite_mode: bool,
    db: AsyncSession,
) -> Reply:
    if lat is None or lon is None:
        parsed_lat, parsed_lon = _extract_coords(text)
        if parsed_lat is not None and parsed_lon is not None:
            lat, lon = parsed_lat, parsed_lon

    if lat is not None and lon is not None:
        from app.routers.sos import _handle_sos

        resp, incident = await _handle_sos(
            str(chat_id), lat, lon, language, False, db, return_incident=True
        )
        if lite_mode:
            if incident.nearest_facility_id:
                fac = await db.get(Facility, incident.nearest_facility_id)
                if fac is not None:
                    dist = haversine_km(lat, lon, fac.lat, fac.lon)
                    lite_text = templates.sos_reply_lite(fac.name, dist, fac.type)
                    return Reply(text=lite_text, buttons=None, intent="sos", language=language, lite=True)
            return Reply(
                text=templates.sos_no_facility_lite(),
                buttons=None,
                intent="sos",
                language=language,
                lite=True,
            )
        return Reply(text=resp.text, buttons=None, intent="sos", language=language, lite=False)

    if lite_mode:
        return Reply(
            text=templates.sos_need_location_lite(),
            buttons=None,
            intent="sos",
            language=language,
            lite=True,
        )

    if channel == "telegram":
        if language == "hi":
            reply_text = (
                "[आपातकाल सूचना प्राप्त]\n"
                "कृपया नीचे दिए गए 'आपातकाल SOS (लोकेशन भेजें)' बटन पर टैप करें या अपना GPS लोकेशन पिन भेजें।\n"
                "हेल्पलाइन: पुलिस 112 | एम्बुलेंस 108। यह डेमो कोई सहायता दल नहीं भेजता।"
            )
        else:
            reply_text = (
                "[SOS EMERGENCY DETECTED]\n"
                "Tap 'Emergency SOS (Send Location)' or send your GPS location pin to log this demo incident.\n"
                "Call 112 (police) or 108 (ambulance) yourself. This demo dispatches no responders."
            )
        return Reply(text=reply_text, buttons=None, intent="sos", language=language, lite=False)

    msg_text, _ = templates.menu(language)
    reply_text = (
        "[SOS DETECTED] Send your GPS coordinates or location pin to record this demo incident "
        "and find the nearest listed demo facility. Call 112 (police) or 108 (ambulance) yourself. "
        "No response team is dispatched.\n\n"
        + msg_text
    )
    return Reply(text=reply_text, buttons=None, intent="sos", language=language, lite=False)


async def _handle_pending_state(
    pending: str,
    chat_id: str,
    normalized_text: str,
    lower_norm: str,
    session: dict,
    language: str,
    lite_mode: bool,
    db: AsyncSession,
) -> Optional[Reply]:
    states = list(sim_engine.zone_state.values())
    zone_names_map, available_zone_names = await _load_zone_names(db, states)

    if pending == "__awaiting_zone__":
        if lower_norm in {"cancel", "stop", "no", "nahi", "नहीं"} or intent_module.classify_keywords(normalized_text) == "unsubscribe":
            session["consent_pending"] = None
            return None if intent_module.classify_keywords(normalized_text) == "unsubscribe" else _format_reply(
                "Subscription cancelled." if language == "en" else "सदस्यता रद्द।",
                ["Menu"],
                "subscribe",
                language,
                lite_mode,
            )

        matched_zid = intent_module.find_matching_zone_id(normalized_text)
        if matched_zid:
            session["consent_pending"] = matched_zid
            zone_name = zone_names_map.get(matched_zid, matched_zid.replace("-", " ").title())
            return _format_reply(
                templates.subscription_consent_en(zone_name),
                ["YES", "STOP"],
                "subscribe",
                language,
                lite_mode,
            )

        if intent_module.mentions_unknown_zone(normalized_text):
            return _format_reply(
                _unknown_zone_text(available_zone_names),
                available_zone_names or ["Menu"],
                "subscribe",
                language,
                lite_mode,
            )

        prompt = (
            f"Which zone? Reply with a zone name: {', '.join(available_zone_names)}"
            if available_zone_names
            else "Which zone?"
        )
        return _format_reply(prompt, available_zone_names or ["Menu"], "subscribe", language, lite_mode)

    # Pending consent confirmation for a specific zone_id or "lost_found"
    session["consent_pending"] = None
    if lower_norm in CONSENT_YES_WORDS:
        if pending == "lost_found":
            existing = await db.execute(
                select(LostFoundSubscription).where(LostFoundSubscription.chat_id == str(chat_id))
            )
            if existing.scalar_one_or_none() is None:
                db.add(LostFoundSubscription(chat_id=str(chat_id), language=language))
                await db.commit()
            return _format_reply(
                "Subscribed to generic lost-and-found notices. Reply STOP to unsubscribe.",
                ["Menu"],
                "consent",
                language,
                lite_mode,
            )

        existing = await db.execute(
            select(Subscription).where(
                Subscription.chat_id == str(chat_id),
                Subscription.zone_id == pending,
            )
        )
        if existing.scalar_one_or_none() is None:
            db.add(Subscription(chat_id=str(chat_id), zone_id=pending, language=language))
            await db.commit()
        zone_name = zone_names_map.get(pending, pending.replace("-", " ").title())
        return _format_reply(
            templates.subscription_confirmed_en(zone_name),
            ["Menu"],
            "consent",
            language,
            lite_mode,
        )

    cancelled = "Subscription cancelled." if language == "en" else "सदस्यता रद्द।"
    return _format_reply(cancelled, ["Menu"], "consent", language, lite_mode)


async def handle_message(
    chat_id: str,
    text: str,
    lat: Optional[float],
    lon: Optional[float],
    channel: str,
    db: AsyncSession,
    language: Optional[str] = None,
) -> Reply:
    """Process one incoming user turn across web and Telegram channels."""
    session = session_store.get_or_create(str(chat_id))
    if language:
        session["language"] = language.lower()
    active_lang: str = session.get("language", "en")

    raw_text = (text or "").strip()
    raw_cmd = ""
    normalized_text = raw_text
    if raw_text.startswith("/"):
        parts = raw_text.split()
        raw_cmd = parts[0].lower().split("@")[0]
        if raw_cmd == "/subscribe":
            remainder = " ".join(parts[1:]).strip()
            normalized_text = f"subscribe {remainder}".strip() if remainder else "subscribe"
        elif raw_cmd in _CMD_ALIASES:
            normalized_text = _CMD_ALIASES[raw_cmd]

    lower_norm = normalized_text.lower()

    if raw_cmd == "/lite":
        session["lite"] = True
        return Reply(
            text="Lite mode on. Send /full for full replies.",
            buttons=None,
            intent="lite",
            language=active_lang,
            lite=True,
        )

    if raw_cmd == "/full":
        session["lite"] = False
        _, buttons = templates.menu(active_lang)
        return Reply(
            text="Full mode restored.",
            buttons=buttons,
            intent="full",
            language=active_lang,
            lite=False,
        )

    lite_mode = bool(session.get("lite", False))

    # Language selection shortcuts
    target_lang = _detect_target_language(raw_text)
    if target_lang is not None:
        session["language"] = target_lang
        reply_text, buttons = templates.language_switched(target_lang)
        return _format_reply(reply_text, buttons, "language_switch", target_lang, lite_mode)

    if _is_language_picker_request(raw_text):
        return _format_reply(
            "Select your preferred language / अपनी भाषा चुनें:",
            list(LANGUAGE_NAMES.values()),
            "language_picker",
            active_lang,
            lite_mode,
        )

    # /start, /help, /menu must show the menu BEFORE SOS checks
    if raw_cmd in {"/start", "/help", "/menu"}:
        reply_text, buttons = templates.menu(active_lang)
        return _format_reply(reply_text, buttons, "menu", active_lang, lite_mode)

    # SOS check BEFORE LLM and BEFORE pending consent flows (AGENTS Rule 5).
    # Trigger SOS on SOS keywords/phrases or a bare location pin with no text.
    if is_sos(normalized_text) or (not normalized_text and lat is not None and lon is not None):
        return await _handle_sos_message(
            str(chat_id), normalized_text, lat, lon, channel, active_lang, lite_mode, db
        )

    # Pending subscription zone selection or yes/no consent
    pending = session.get("consent_pending")
    if pending:
        pending_reply = await _handle_pending_state(
            pending, str(chat_id), normalized_text, lower_norm, session, active_lang, lite_mode, db
        )
        if pending_reply is not None:
            return pending_reply

    # Intent classification (keyword rules first; optional Gemini fallback when key is set)
    detected_intent = await intent_module.classify(normalized_text, active_lang)

    if detected_intent == "language_switch":
        return _format_reply(
            "Select your preferred language / अपनी भाषा चुनें:",
            list(LANGUAGE_NAMES.values()),
            "language_picker",
            active_lang,
            lite_mode,
        )

    if detected_intent == "website":
        dash_url = normalize_dashboard_url(settings.dashboard_url)
        reply_text, buttons = templates.website_reply(active_lang, dashboard_url=dash_url)
        if lite_mode:
            reply_text = f"Live dashboard: {dash_url} [SIM]"
        return _format_reply(reply_text, buttons, "website", active_lang, lite_mode)

    if detected_intent == "facilities":
        reply_text, buttons = templates.facilities_reply(active_lang)
        if lite_mode:
            reply_text = "Helplines: Police 112, Ambulance 108, Mela 1916, Disaster 1077."
        return _format_reply(reply_text, buttons, "facilities", active_lang, lite_mode)

    if detected_intent == "lost_person":
        reply_text, buttons = templates.lost_person_reply(active_lang)
        if lite_mode:
            reply_text = "Submit a text report in Lost & Found or visit the nearest help point. Helpline: 112."
        return _format_reply(reply_text, buttons, "lost_person", active_lang, lite_mode)

    if detected_intent == "found_person":
        reply_text, buttons = templates.found_person_reply(active_lang)
        if lite_mode:
            reply_text = "Escort person to nearest Police Post or file a Found report in Lost & Found. Call 112."
        return _format_reply(reply_text, buttons, "found_person", active_lang, lite_mode)

    if detected_intent == "unsubscribe":
        await db.execute(delete(LostFoundSubscription).where(LostFoundSubscription.chat_id == str(chat_id)))
        await db.execute(delete(Subscription).where(Subscription.chat_id == str(chat_id)))
        await db.commit()
        session["consent_pending"] = None
        return _format_reply("Unsubscribed", ["Menu"], "unsubscribe", active_lang, lite_mode)

    if detected_intent == "subscribe":
        if any(word in lower_norm for word in ("lost", "found", "missing", "gum", "खो", "गुम")):
            session["consent_pending"] = "lost_found"
            return _format_reply(
                "Subscribe to generic lost-and-found notices? We will not send names or clothing details. "
                "Reply YES to consent or STOP to cancel.",
                ["YES", "STOP"],
                "subscribe",
                active_lang,
                lite_mode,
            )

        states = list(sim_engine.zone_state.values())
        zone_names_map, available_zone_names = await _load_zone_names(db, states)
        matched_zid = intent_module.find_matching_zone_id(normalized_text)
        if matched_zid is None:
            if intent_module.mentions_unknown_zone(normalized_text):
                return _format_reply(
                    _unknown_zone_text(available_zone_names),
                    available_zone_names or ["Menu"],
                    "subscribe",
                    active_lang,
                    lite_mode,
                )
            session["consent_pending"] = "__awaiting_zone__"
            prompt = (
                f"Which zone? Reply with a zone name: {', '.join(available_zone_names)}"
                if available_zone_names
                else "Which zone?"
            )
            return _format_reply(prompt, available_zone_names or ["Menu"], "subscribe", active_lang, lite_mode)

        session["consent_pending"] = matched_zid
        zone_name = zone_names_map.get(matched_zid, matched_zid.replace("-", " ").title())
        return _format_reply(
            templates.subscription_consent_en(zone_name),
            ["YES", "STOP"],
            "subscribe",
            active_lang,
            lite_mode,
        )

    if detected_intent == "ticket":
        states = list(sim_engine.zone_state.values())
        zone_names_map, available_zone_names = await _load_zone_names(db, states)
        if states:
            safest_state = min(states, key=lambda s: s.density)
            safe_zone_name = zone_names_map.get(
                safest_state.zone_id, safest_state.zone_id.replace("-", " ").title()
            )
        elif available_zone_names:
            safe_zone_name = available_zone_names[0]
        else:
            return _format_reply(
                "No zone telemetry available yet.",
                ["Menu"],
                "ticket",
                active_lang,
                lite_mode,
            )
        pass_code = f"KR-SNAN-2027-{random.randint(1000, 9999)}"
        reply_text, buttons = templates.ticket_reply(active_lang, zone_name=safe_zone_name, pass_code=pass_code)
        if lite_mode:
            reply_text = f"Demo token {pass_code} for {safe_zone_name}. Not a valid pass."
        return _format_reply(reply_text, buttons, "ticket", active_lang, lite_mode)

    if detected_intent == "divert":
        states = list(sim_engine.zone_state.values())
        if not states:
            msg = "No zone telemetry available yet." if active_lang == "en" else "डेटा उपलब्ध नहीं है।"
            return _format_reply(msg, ["Menu"], "divert", active_lang, lite_mode)

        zone_names_map, available_zone_names = await _load_zone_names(db, states)
        matched_zid = intent_module.find_matching_zone_id(normalized_text)
        if matched_zid is None and intent_module.mentions_unknown_zone(normalized_text):
            return _format_reply(
                _unknown_zone_text(available_zone_names),
                ["Menu"],
                "divert",
                active_lang,
                lite_mode,
            )
        if matched_zid is None:
            matched_zid = await _resolve_zone_id_by_coords(lat, lon, db)

        worst = next((s for s in states if s.zone_id == matched_zid), None) if matched_zid else None
        if matched_zid and worst is None:
            return _format_reply(
                _unknown_zone_text(available_zone_names),
                ["Menu"],
                "divert",
                active_lang,
                lite_mode,
            )
        if worst is None:
            worst = max(states, key=lambda s: s.density)

        curr_name = zone_names_map.get(worst.zone_id, worst.zone_id)
        if worst.divert_to is None:
            if worst.level in ("green", "yellow"):
                msg = (
                    f"{curr_name} में अभी स्थिति सामान्य ({worst.level}) है, मार्ग बदलने की आवश्यकता नहीं है। [SIMULATED DATA]"
                    if active_lang == "hi"
                    else f"{curr_name} is currently {worst.level.upper()} ({worst.density:.2f} p/m²). No diversion needed right now. [SIMULATED DATA]"
                )
                if lite_mode:
                    msg = f"{curr_name}: {worst.level.upper()} ({worst.density:.2f}/m2). No divert needed. [SIM]"
                return _format_reply(msg, ["Menu"], "divert", active_lang, lite_mode)
            reply_text, buttons = templates.no_safe_divert_reply()
            return _format_reply(reply_text, buttons, "divert", active_lang, lite_mode)

        target_name = zone_names_map.get(worst.divert_to, worst.divert_to)
        if lite_mode:
            return Reply(
                text=templates.divert_lite(curr_name, target_name),
                buttons=None,
                intent="divert",
                language=active_lang,
                lite=True,
            )
        reply_text, buttons = templates.divert_reply(active_lang, target_zone=target_name, current_zone=curr_name)
        return Reply(text=reply_text, buttons=buttons, intent="divert", language=active_lang, lite=False)

    if detected_intent == "crowd_status":
        states = list(sim_engine.zone_state.values())
        if not states:
            msg = "No zone telemetry available yet." if active_lang == "en" else "डेटा उपलब्ध नहीं है।"
            return _format_reply(msg, ["Menu"], "crowd_status", active_lang, lite_mode)

        zone_names_map, available_zone_names = await _load_zone_names(db, states)
        matched_zid = intent_module.find_matching_zone_id(normalized_text)
        explicit_zone_named = matched_zid is not None
        if matched_zid is None and not intent_module.mentions_unknown_zone(normalized_text):
            matched_zid = await _resolve_zone_id_by_coords(lat, lon, db)

        if matched_zid:
            matched_state = next((s for s in states if s.zone_id == matched_zid), None)
            if matched_state is None:
                if explicit_zone_named:
                    return _format_reply(
                        _unknown_zone_text(available_zone_names),
                        ["Menu"],
                        "crowd_status",
                        active_lang,
                        lite_mode,
                    )
                targets = sorted(states, key=lambda s: s.density, reverse=True)[:3]
            else:
                targets = [matched_state]
        elif intent_module.mentions_unknown_zone(normalized_text):
            return _format_reply(
                _unknown_zone_text(available_zone_names),
                ["Menu"],
                "crowd_status",
                active_lang,
                lite_mode,
            )
        else:
            targets = sorted(states, key=lambda s: s.density, reverse=True)[:3]

        if lite_mode:
            if len(targets) == 1:
                s = targets[0]
                z_name = zone_names_map.get(s.zone_id, s.zone_id)
                d_name = zone_names_map.get(s.divert_to) if s.divert_to else None
                lite_text = templates.crowd_status_lite(
                    z_name, s.count, s.density, s.level, s.forecast_minutes, d_name
                )
            else:
                entries = [
                    (zone_names_map.get(s.zone_id, s.zone_id), s.level, s.density)
                    for s in targets
                ]
                lite_text = templates.crowd_top_lite(entries)
            return Reply(text=lite_text, buttons=None, intent="crowd_status", language=active_lang, lite=True)

        chunks: list[str] = []
        buttons: Optional[list[str]] = None
        for s in targets:
            zone_name = zone_names_map.get(s.zone_id, s.zone_id)
            divert_name = zone_names_map.get(s.divert_to) if s.divert_to else None
            chunk, chunk_buttons = templates.crowd_status(
                active_lang,
                zone_name,
                s.count,
                s.density,
                s.level,
                s.forecast_minutes,
                divert_name,
            )
            chunks.append(chunk)
            if buttons is None:
                buttons = chunk_buttons
        return Reply(
            text="\n\n".join(chunks),
            buttons=buttons,
            intent="crowd_status",
            language=active_lang,
            lite=False,
        )

    # Default: menu
    reply_text, buttons = templates.menu(active_lang)
    if lite_mode:
        reply_text = "Commands: crowd, divert, facilities, lost, found, subscribe, /full, help (SOS)."
    return _format_reply(reply_text, buttons, "menu", active_lang, lite_mode)
