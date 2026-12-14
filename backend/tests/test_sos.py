"""Tests for SOS utilities (M6)."""
import json
import pathlib
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.chat import templates
from app.database import Base
from app.models import Facility, Incident
from app.routers.chat import chat as chat_endpoint
from app.routers.sos import _handle_sos, sos
from app.schemas import ChatRequest, SOSRequest
from app.sos import is_sos, haversine_km, find_nearest_facility, build_sos_reply

FACILITIES_JSON = pathlib.Path(__file__).resolve().parents[2] / "data" / "facilities.json"
EMERGENCY_TYPES = ("medical", "hospital", "police")

FACILITIES = [
    {"id": "f1", "name": "First Aid Post A", "lat": 29.9256, "lon": 78.1642},
    {"id": "f2", "name": "Police Post 1",    "lat": 29.9300, "lon": 78.1700},
]

def test_is_sos_english():
    assert is_sos("help") is True
    assert is_sos("I need help!") is True

def test_is_sos_hindi():
    assert is_sos("बचाओ") is True

def test_is_sos_false():
    assert is_sos("hello how are you") is False

def test_haversine_same_point():
    assert haversine_km(29.9, 78.1, 29.9, 78.1) == pytest.approx(0.0, abs=1e-6)

def test_haversine_known():
    # Rough check: two points ~1 km apart
    d = haversine_km(29.9256, 78.1642, 29.9300, 78.1700)
    assert 0.5 < d < 2.0

def test_nearest_facility():
    nearest = find_nearest_facility(29.9260, 78.1645, FACILITIES)
    assert nearest["id"] == "f1"

def test_build_sos_reply():
    reply = build_sos_reply(FACILITIES[0], 29.9260, 78.1645)
    assert "First Aid Post A" in reply
    assert "maps.google.com" in reply

def test_no_facilities():
    assert find_nearest_facility(0, 0, []) is None


def test_nearest_emergency_facility_skips_toilet():
    facilities = json.loads(FACILITIES_JSON.read_text(encoding="utf-8"))["facilities"]
    toilet = next(f for f in facilities if f["id"] == "toilet-ggu-1")
    nearest = find_nearest_facility(
        toilet["lat"], toilet["lon"], facilities, types=EMERGENCY_TYPES
    )
    assert nearest is not None
    assert nearest["id"] != "toilet-ggu-1"
    assert nearest["type"] in EMERGENCY_TYPES


def test_find_nearest_facility_empty_after_type_filter():
    facilities = json.loads(FACILITIES_JSON.read_text(encoding="utf-8"))["facilities"]
    toilets_only = [f for f in facilities if f["type"] == "toilet"]
    assert find_nearest_facility(29.9268, 78.0025, toilets_only, types=EMERGENCY_TYPES) is None


def test_sos_templates_include_type_and_112_108():
    expected_suffix = "Call 112 (police) or 108 (ambulance) yourself. This demo dispatches no responders."
    en = templates.sos_reply_en("Medical Post", 0.2, "https://maps.google.com/?q=29.9,78.0", facility_type="medical")
    hi = templates.sos_reply_hi("Medical Post", 0.2, "https://maps.google.com/?q=29.9,78.0", facility_type="medical")
    assert "medical" in en.lower()
    assert "medical" in hi.lower()
    assert en.endswith(expected_suffix)
    assert hi.endswith(expected_suffix)


def test_build_sos_reply_no_facility_112_108():
    reply = build_sos_reply(None, 29.9268, 78.0025)
    assert "112" in reply
    assert "108" in reply
    assert "This demo dispatches no responders." in reply


@pytest.mark.asyncio
async def test_sos_no_emergency_facility_still_records_incident():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    facilities = json.loads(FACILITIES_JSON.read_text(encoding="utf-8"))["facilities"]
    toilet = next(f for f in facilities if f["id"] == "toilet-ggu-1")

    async with session_maker() as db:
        db.add(Facility(**toilet))
        await db.commit()

        with patch("app.routers.sos.sim_engine.broadcast_incident", new=AsyncMock()):
            resp = await _handle_sos("chat-1", toilet["lat"], toilet["lon"], "en", False, db)

        incidents = (await db.execute(select(Incident))).scalars().all()
        assert len(incidents) == 1
        assert incidents[0].nearest_facility_id is None
        assert "112" in resp.text
        assert "108" in resp.text
        assert "This demo dispatches no responders." in resp.text

    await engine.dispose()


@pytest.mark.asyncio
async def test_post_sos_returns_created_incident_and_emergency_facility():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    facilities = json.loads(FACILITIES_JSON.read_text(encoding="utf-8"))["facilities"]
    toilet = next(f for f in facilities if f["id"] == "toilet-ggu-1")

    async with session_maker() as db:
        for fac in facilities:
            db.add(Facility(**fac))
        await db.commit()

        with patch("app.routers.sos.sim_engine.broadcast_incident", new=AsyncMock()):
            res1 = await sos(SOSRequest(chat_id="chat-a", lat=toilet["lat"], lon=toilet["lon"]), db)
            res2 = await sos(SOSRequest(chat_id="chat-b", lat=toilet["lat"], lon=toilet["lon"]), db)

        assert res2.incident_id > res1.incident_id
        inc2 = await db.get(Incident, res2.incident_id)
        assert inc2 is not None
        assert inc2.nearest_facility_id != "toilet-ggu-1"
        fac = await db.get(Facility, inc2.nearest_facility_id)
        assert fac is not None and fac.type in EMERGENCY_TYPES
        assert res2.reply.endswith(
            "Call 112 (police) or 108 (ambulance) yourself. This demo dispatches no responders."
        )

    await engine.dispose()


def test_is_sos_whole_words_and_phrases():
    for positive in [
        "help",
        "bachao",
        "ambulance",
        "my father collapsed",
        "fire",
        "bleeding",
        "unconscious",
        "heart attack",
        "cant breathe",
        "can't breathe",
        "stampede",
        "crushed",
        "bacha lo",
        "bchao",
        "bachaao",
        "madat",
    ]:
        assert is_sos(positive) is True, f"Expected SOS True for {positive!r}"

    for negative in [
        "helpline",
        "helpful",
        "/help",
        "/start",
        "/menu",
        "campfire",
    ]:
        assert is_sos(negative) is False, f"Expected SOS False for {negative!r}"


@pytest.mark.asyncio
async def test_chat_slash_menu_commands_before_sos():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    async with session_maker() as db:
        for cmd in ("/start", "/help", "/menu"):
            resp = await chat_endpoint(ChatRequest(chat_id="menu-chat", text=cmd, language="en"), db)
            assert "[SOS DETECTED]" not in resp.text
            assert "Available Services:" in resp.text

        with patch("app.chat.intent.classify", side_effect=AssertionError("LLM/intent should not be called on SOS")):
            sos_resp = await chat_endpoint(ChatRequest(chat_id="sos-chat", text="help", language="en"), db)
        assert "[SOS DETECTED]" in sos_resp.text

    await engine.dispose()


@pytest.mark.asyncio
async def test_telegram_process_sos_fallback_message():
    from app.adapters import telegram as tg_adapter

    with patch("app.database.AsyncSessionLocal", side_effect=RuntimeError("db unavailable")), \
         patch("app.sos.find_nearest_facility", return_value=None):
        reply = await tg_adapter._process_sos("tg-1", 29.9268, 78.0025, "en", False)

    assert reply == "Could not record your SOS. Call 112 (police) or 108 (ambulance) now."


@pytest.mark.asyncio
async def test_telegram_menu_commands_before_sos():
    import asyncio
    from types import SimpleNamespace
    from app.adapters import telegram as tg_adapter

    handlers = []

    class FakeUpdater:
        async def start_polling(self, **kwargs):
            return None

        async def stop(self):
            return None

    class FakeApp:
        def __init__(self):
            self.updater = FakeUpdater()

        def add_handler(self, handler):
            handlers.append(handler)

        def add_error_handler(self, handler):
            pass

        async def initialize(self):
            pass

        async def start(self):
            pass

        async def stop(self):
            pass

        async def shutdown(self):
            pass

    class FakeBuilder:
        def token(self, _):
            return self

        def build(self):
            return FakeApp()

    fake_app_cls = SimpleNamespace(builder=lambda: FakeBuilder())
    tg_adapter._tg_sessions.clear()

    with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "123456:fake-token"}), \
         patch("telegram.ext.Application", fake_app_cls):
        task = asyncio.create_task(tg_adapter.run_polling())
        try:
            while not handlers:
                await asyncio.sleep(0.01)

            generic_handler = handlers[-1].callback

            # Even if consent_pending is active, /start, /help, /menu must show menu before SOS/consent
            tg_adapter._tg_sessions["999"] = {"language": "en", "lite": False, "consent_pending": "har-ki-pauri"}
            for text in ("/start", "/help", "/menu"):
                replies = []

                async def fake_reply(msg, **kwargs):
                    replies.append(msg)

                update = SimpleNamespace(
                    effective_chat=SimpleNamespace(id=999),
                    effective_user=SimpleNamespace(username="tester"),
                    message=SimpleNamespace(text=text, location=None, reply_text=fake_reply),
                    effective_message=None,
                )
                await generic_handler(update, None)
                assert replies, f"Expected reply for {text}"
                assert "Available Services:" in replies[0]
                assert "SOS EMERGENCY" not in replies[0]

            # Plain 'help' must still trigger SOS
            sos_replies = []

            async def fake_sos_reply(msg, **kwargs):
                sos_replies.append(msg)

            sos_update = SimpleNamespace(
                effective_chat=SimpleNamespace(id=999),
                effective_user=SimpleNamespace(username="tester"),
                message=SimpleNamespace(text="help", location=None, reply_text=fake_sos_reply),
                effective_message=None,
            )
            await generic_handler(sos_update, None)
            assert sos_replies
            assert "SOS EMERGENCY" in sos_replies[0]
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
