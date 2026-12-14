"""Regression tests for proactive zone alerts and Telegram send_text (Task 13)."""
import asyncio
import json
import pathlib
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import Base
from app.models import Subscription, Zone, utc_now
from app.risk import ZoneState

ZONES_GEOJSON = pathlib.Path(__file__).resolve().parents[2] / "data" / "zones.geojson"


async def _setup_alert_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    zones_raw = json.loads(ZONES_GEOJSON.read_text(encoding="utf-8"))
    async with session_maker() as db:
        for feat in zones_raw["features"]:
            p = feat["properties"]
            z = Zone(
                id=p["id"],
                name=p["name"],
                area_m2=p["area_m2"],
                capacity_assumed=p["capacity_assumed"],
            )
            z.adjacency = p["adjacency"]
            z.geometry = feat["geometry"]
            db.add(z)
        await db.commit()
    return engine, session_maker


@pytest.mark.asyncio
async def test_one_alert_per_level_change_and_no_alert_for_green():
    from app.alerts import process_level_changes

    engine, session_maker = await _setup_alert_db()
    sent: list[tuple[str, str]] = []

    async def fake_send(chat_id: str, text: str) -> bool:
        sent.append((chat_id, text))
        return True

    states = {
        "har-ki-pauri": ZoneState(zone_id="har-ki-pauri", level="orange", divert_to="subhash-ghat"),
        "subhash-ghat": ZoneState(zone_id="subhash-ghat", level="green"),
    }

    try:
        async with session_maker() as db:
            db.add(Subscription(chat_id="tg-en-1", zone_id="har-ki-pauri", language="en"))
            db.add(Subscription(chat_id="tg-hi-1", zone_id="har-ki-pauri", language="hi"))
            db.add(Subscription(chat_id="tg-other-1", zone_id="subhash-ghat", language="en"))
            await db.commit()

            # Staying green sends no alerts
            count_green = await process_level_changes(
                {"har-ki-pauri": "green", "subhash-ghat": "green"},
                {"har-ki-pauri": "green", "subhash-ghat": "green"},
                {"har-ki-pauri": None, "subhash-ghat": None},
                db=db,
                sender=fake_send,
                zone_states=states,
            )
            assert count_green == 0
            assert sent == []

            # Rising green -> orange sends one alert per subscriber with divert name & SIMULATED DATA
            count_orange = await process_level_changes(
                {"har-ki-pauri": "green", "subhash-ghat": "green"},
                {"har-ki-pauri": "orange", "subhash-ghat": "green"},
                {"har-ki-pauri": 15.0, "subhash-ghat": None},
                db=db,
                sender=fake_send,
                zone_states=states,
            )
            assert count_orange == 2
            assert len(sent) == 2

            by_chat = dict(sent)
            assert "Har Ki Pauri" in by_chat["tg-en-1"]
            assert "Subhash Ghat" in by_chat["tg-en-1"]
            assert "SIMULATED DATA" in by_chat["tg-en-1"]

            assert "Har Ki Pauri" in by_chat["tg-hi-1"]
            assert "Subhash Ghat" in by_chat["tg-hi-1"]
            assert "SIMULATED DATA" in by_chat["tg-hi-1"]

            # Even if last_alerted_at were cleared, staying at orange sends no extra alert
            subs = (
                await db.execute(select(Subscription).where(Subscription.zone_id == "har-ki-pauri"))
            ).scalars().all()
            for s in subs:
                assert s.last_alerted_at is not None
                s.last_alerted_at = None
            await db.commit()

            count_same = await process_level_changes(
                {"har-ki-pauri": "orange", "subhash-ghat": "green"},
                {"har-ki-pauri": "orange", "subhash-ghat": "green"},
                {"har-ki-pauri": 15.0, "subhash-ghat": None},
                db=db,
                sender=fake_send,
                zone_states=states,
            )
            assert count_same == 0

            # Dropping red -> orange sends no alert
            count_drop = await process_level_changes(
                {"har-ki-pauri": "red"},
                {"har-ki-pauri": "orange"},
                {"har-ki-pauri": None},
                db=db,
                sender=fake_send,
                zone_states=states,
            )
            assert count_drop == 0
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_alert_cooldown_respected():
    from app.alerts import process_level_changes

    engine, session_maker = await _setup_alert_db()
    sent: list[tuple[str, str]] = []

    async def fake_send(chat_id: str, text: str) -> bool:
        sent.append((chat_id, text))
        return True

    states = {
        "har-ki-pauri": ZoneState(zone_id="har-ki-pauri", level="orange", divert_to="brahmakund"),
    }

    try:
        async with session_maker() as db:
            db.add(Subscription(chat_id="tg-cool-1", zone_id="har-ki-pauri", language="en"))
            await db.commit()

            # 1st alert on green -> orange
            c1 = await process_level_changes(
                {"har-ki-pauri": "green"},
                {"har-ki-pauri": "orange"},
                {},
                db=db,
                sender=fake_send,
                zone_states=states,
            )
            assert c1 == 1

            # Escalation orange -> red inside cooldown window is suppressed
            states["har-ki-pauri"].level = "red"
            c2 = await process_level_changes(
                {"har-ki-pauri": "orange"},
                {"har-ki-pauri": "red"},
                {},
                db=db,
                sender=fake_send,
                zone_states=states,
            )
            assert c2 == 0
            assert len(sent) == 1

            # After cooldown elapses (> ALERT_COOLDOWN_MINUTES), next trigger sends again
            sub = (
                await db.execute(select(Subscription).where(Subscription.chat_id == "tg-cool-1"))
            ).scalar_one()
            sub.last_alerted_at = utc_now() - timedelta(minutes=11)
            await db.commit()

            c3 = await process_level_changes(
                {"har-ki-pauri": "orange"},
                {"har-ki-pauri": "red"},
                {},
                db=db,
                sender=fake_send,
                zone_states=states,
            )
            assert c3 == 1
            assert len(sent) == 2
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_forecast_under_10_triggers_alert():
    from app.alerts import process_level_changes

    engine, session_maker = await _setup_alert_db()
    sent: list[tuple[str, str]] = []

    async def fake_send(chat_id: str, text: str) -> bool:
        sent.append((chat_id, text))
        return True

    states = {
        "har-ki-pauri": ZoneState(zone_id="har-ki-pauri", level="yellow", divert_to="ganga-ghat-upper"),
    }

    try:
        async with session_maker() as db:
            db.add(Subscription(chat_id="tg-fc-1", zone_id="har-ki-pauri", language="en"))
            await db.commit()

            # Forecast >= 10 while staying yellow -> no alert
            c_far = await process_level_changes(
                {"har-ki-pauri": "yellow"},
                {"har-ki-pauri": "yellow"},
                {"har-ki-pauri": 12.0},
                db=db,
                sender=fake_send,
                zone_states=states,
            )
            assert c_far == 0

            # Forecast < 10 -> sends 1 alert including divert zone name & SIMULATED DATA
            c_soon = await process_level_changes(
                {"har-ki-pauri": "yellow"},
                {"har-ki-pauri": "yellow"},
                {"har-ki-pauri": 8.0},
                db=db,
                sender=fake_send,
                zone_states=states,
            )
            assert c_soon == 1
            assert "Ganga Ghat (Upper)" in sent[0][1]
            assert "SIMULATED DATA" in sent[0][1]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_telegram_send_text_disabled_and_enabled():
    from app.adapters import telegram as tg_adapter

    prev = tg_adapter._telegram_application
    try:
        tg_adapter._telegram_application = None
        assert await tg_adapter.send_text("12345", "hello") is False

        send_mock = AsyncMock()
        tg_adapter._telegram_application = SimpleNamespace(
            bot=SimpleNamespace(send_message=send_mock)
        )
        assert await tg_adapter.send_text("12345", "alert text") is True
        send_mock.assert_awaited_once_with(chat_id="12345", text="alert text")
    finally:
        tg_adapter._telegram_application = prev


@pytest.mark.asyncio
async def test_run_forever_calls_process_level_changes_and_survives_errors():
    from app.sim import engine

    tick_payload = {
        "old_levels": {"har-ki-pauri": "green"},
        "new_levels": {"har-ki-pauri": "orange"},
        "forecasts": {"har-ki-pauri": 9.0},
    }
    tick_mock = AsyncMock(return_value=tick_payload)
    alerts_mock = AsyncMock(side_effect=[RuntimeError("db down"), 1])

    sleep_calls = 0

    async def fake_sleep(_seconds):
        nonlocal sleep_calls
        sleep_calls += 1
        if sleep_calls >= 3:
            raise asyncio.CancelledError

    with patch.object(engine, "tick", tick_mock), \
         patch("app.alerts.process_level_changes", alerts_mock), \
         patch("app.sim.engine.asyncio.sleep", side_effect=fake_sleep):
        with pytest.raises(asyncio.CancelledError):
            await engine.run_forever()

    assert tick_mock.await_count == 2
    assert alerts_mock.await_count == 2
