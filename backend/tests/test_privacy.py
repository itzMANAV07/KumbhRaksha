"""Regression tests for log privacy and PII redaction (Task 8)."""
import asyncio
import hashlib
import json
import logging
import pathlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import Base
from app.models import Facility, Zone
from app.routers.sos import _handle_sos

ZONES_GEOJSON = pathlib.Path(__file__).resolve().parents[2] / "data" / "zones.geojson"
FACILITIES_JSON = pathlib.Path(__file__).resolve().parents[2] / "data" / "facilities.json"


def test_privacy_anon_helper():
    from app.privacy import anon

    expected = hashlib.sha256(b"987654321").hexdigest()[:8]
    assert anon("987654321") == expected
    assert anon(987654321) == expected
    assert len(expected) == 8


@pytest.mark.asyncio
async def test_telegram_logs_redact_text_username_and_chat_id(caplog):
    from app.adapters import telegram as tg_adapter
    from app.privacy import anon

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

    with caplog.at_level(logging.INFO), \
         patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "123456:fake-token"}), \
         patch("telegram.ext.Application", fake_app_cls):
        task = asyncio.create_task(tg_adapter.run_polling())
        try:
            while not handlers:
                await asyncio.sleep(0.01)

            generic_handler = handlers[-1].callback
            replies = []

            async def fake_reply(msg, **kwargs):
                replies.append(msg)

            update = SimpleNamespace(
                effective_chat=SimpleNamespace(id=987654321),
                effective_user=SimpleNamespace(username="rahul_parent"),
                message=SimpleNamespace(
                    text="my son Rahul is lost",
                    location=None,
                    reply_text=fake_reply,
                ),
                effective_message=None,
            )
            await generic_handler(update, None)
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    assert "my son Rahul is lost" not in caplog.text
    assert "Rahul" not in caplog.text
    assert "rahul_parent" not in caplog.text
    assert "987654321" not in caplog.text
    assert anon("987654321") in caplog.text
    assert "intent=" in caplog.text
    assert "lang=en" in caplog.text


@pytest.mark.asyncio
async def test_sos_logs_only_incident_id(caplog):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    zones_raw = json.loads(ZONES_GEOJSON.read_text(encoding="utf-8"))
    facs_raw = json.loads(FACILITIES_JSON.read_text(encoding="utf-8"))
    async with session_maker() as db:
        for feature in zones_raw["features"]:
            props = feature["properties"]
            z = Zone(
                id=props["id"],
                name=props["name"],
                area_m2=props["area_m2"],
                capacity_assumed=props["capacity_assumed"],
            )
            z.adjacency = props["adjacency"]
            z.geometry = feature["geometry"]
            db.add(z)
        for fac in facs_raw["facilities"]:
            db.add(Facility(**fac))
        await db.commit()

        with caplog.at_level(logging.INFO), \
             patch("app.routers.sos.sim_engine.broadcast_incident", new=AsyncMock()):
            await _handle_sos("secret-chat-777", 29.9268, 78.0025, "en", False, db)

    await engine.dispose()

    assert "secret-chat-777" not in caplog.text
    assert "29.9268" not in caplog.text
    assert "78.0025" not in caplog.text
    assert "ref=" not in caplog.text
    assert "SOS incident 1 created" in caplog.text


def test_main_sets_telegram_loggers_to_warning():
    import app.main  # noqa: F401

    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("telegram").level == logging.WARNING
    assert logging.getLogger("telegram.ext").level == logging.WARNING
