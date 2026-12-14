"""Regression tests for validation, rate limits, SOS dedupe, CANCEL, area check, CORS, and scenario 422 (Task 10)."""
import asyncio
import json
import pathlib
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import Settings, settings
from app.database import Base, get_db
from app.main import app
from app.models import Facility, Incident, Zone, utc_now
from app.schemas import FacilitySchema

ZONES_GEOJSON = pathlib.Path(__file__).resolve().parents[2] / "data" / "zones.geojson"
FACILITIES_JSON = pathlib.Path(__file__).resolve().parents[2] / "data" / "facilities.json"


async def _setup_test_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    zones_raw = json.loads(ZONES_GEOJSON.read_text(encoding="utf-8"))
    facs_raw = json.loads(FACILITIES_JSON.read_text(encoding="utf-8"))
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
        for fac in facs_raw["facilities"]:
            db.add(Facility(**fac))
        await db.commit()
    return engine, session_maker


def test_facility_schema_lat_lon_bounds():
    with pytest.raises(ValidationError):
        FacilitySchema(id="f1", name="Bad", type="medical", lat=95.0, lon=78.0)
    with pytest.raises(ValidationError):
        FacilitySchema(id="f2", name="Bad", type="medical", lat=29.9, lon=-185.0)


@pytest.mark.asyncio
async def test_schema_validation_and_unknown_zone_422(monkeypatch):
    from app import ratelimit

    ratelimit.reset_all()
    engine, session_maker = await _setup_test_db()

    async def override_get_db():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # ChatRequest validation
            assert (await client.post("/chat", json={"chat_id": "bad id!", "text": "hi"})).status_code == 422
            assert (await client.post("/chat", json={"chat_id": "u" * 65, "text": "hi"})).status_code == 422
            assert (await client.post("/chat", json={"chat_id": "web_1", "text": "x" * 501})).status_code == 422
            assert (await client.post("/chat", json={"chat_id": "web_1", "text": "hi", "language": "fr"})).status_code == 422
            assert (await client.post("/chat", json={"chat_id": "web_1", "text": "hi", "lat": 91.0, "lon": 78.0})).status_code == 422
            assert (await client.post("/chat", json={"chat_id": "web_1", "text": "hi", "lat": 29.9, "lon": 181.0})).status_code == 422

            # SOSRequest validation
            assert (await client.post("/sos", json={"chat_id": "bad/chat", "lat": 29.9, "lon": 78.0})).status_code == 422
            assert (await client.post("/sos", json={"chat_id": "tg:123", "lat": -91.0, "lon": 78.0})).status_code == 422
            assert (await client.post("/sos", json={"chat_id": "tg:123", "lat": 29.9, "lon": -181.0})).status_code == 422

            # ReportRequest validation + unknown zone_id
            base_report = {
                "type": "lost",
                "reporter_chat_id": "web:user_1-a",
                "name": "Asha",
                "age": 8,
                "clothing_color": "blue",
                "clothing_garment": "kurta",
                "zone_id": "har-ki-pauri",
            }
            assert (await client.post("/report", json={**base_report, "type": "other"})).status_code == 422
            assert (await client.post("/report", json={**base_report, "reporter_chat_id": "bad id"})).status_code == 422
            assert (await client.post("/report", json={**base_report, "age": -1})).status_code == 422
            assert (await client.post("/report", json={**base_report, "age": 121})).status_code == 422
            assert (await client.post("/report", json={**base_report, "name": "n" * 61})).status_code == 422
            assert (await client.post("/report", json={**base_report, "clothing_color": "c" * 61})).status_code == 422
            assert (await client.post("/report", json={**base_report, "clothing_garment": "g" * 61})).status_code == 422
            assert (await client.post("/report", json={**base_report, "zone_id": "no-such-zone"})).status_code == 422

            # Valid report passes
            ok = await client.post("/report", json=base_report)
            assert ok.status_code == 200
    finally:
        ratelimit.reset_all()
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_unknown_scenario_returns_422(monkeypatch):
    monkeypatch.setattr(settings, "operator_api_key", "op-secret")
    monkeypatch.setattr(settings, "demo_mode", False)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/sim/scenario",
            headers={"X-Operator-Key": "op-secret"},
            json={"scenario": "nonexistent_scenario"},
        )
        assert resp.status_code == 422


@pytest.mark.asyncio
async def test_sos_outside_25km_does_not_create_or_broadcast():
    from app import ratelimit
    from app.chat.sessions import session_store

    ratelimit.reset_all()
    session_store.clear()
    engine, session_maker = await _setup_test_db()

    async def override_get_db():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            with patch("app.routers.sos.sim_engine.broadcast_incident", new=AsyncMock()) as mock_bcast:
                # Delhi coordinates (~170 km from Haridwar Mela zones)
                resp = await client.post(
                    "/sos",
                    json={"chat_id": "far-user", "lat": 28.6139, "lon": 77.2090},
                )
                assert resp.status_code == 200
                body = resp.json()
                assert body["incident_id"] is None
                assert "112" in body["reply"]
                assert "108" in body["reply"]
                mock_bcast.assert_not_awaited()

                # Also verify /lite chat with far coordinates does not crash or create an incident
                await client.post("/chat", json={"chat_id": "far-lite", "text": "/lite"})
                lite_resp = await client.post(
                    "/chat",
                    json={"chat_id": "far-lite", "text": "sos 28.6139, 77.2090"},
                )
                assert lite_resp.status_code == 200
                assert len(lite_resp.json()["text"]) <= 200
                assert "112" in lite_resp.json()["text"]
                mock_bcast.assert_not_awaited()

        async with session_maker() as db:
            rows = (await db.execute(select(Incident))).scalars().all()
            assert rows == []
    finally:
        ratelimit.reset_all()
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_sos_dedupe_updates_open_incident_within_5_minutes():
    from app import ratelimit

    ratelimit.reset_all()
    engine, session_maker = await _setup_test_db()

    async def override_get_db():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            with patch("app.routers.sos.sim_engine.broadcast_incident", new=AsyncMock()) as mock_bcast:
                r1 = await client.post(
                    "/sos",
                    json={"chat_id": "dedupe-chat", "lat": 29.9268, "lon": 78.0025},
                )
                r2 = await client.post(
                    "/sos",
                    json={"chat_id": "dedupe-chat", "lat": 29.9235, "lon": 78.0055},
                )
                assert r1.status_code == 200 and r2.status_code == 200
                id1 = r1.json()["incident_id"]
                id2 = r2.json()["incident_id"]
                assert id1 is not None
                assert id2 == id1
                mock_bcast.assert_awaited_once()

                # Age existing incident beyond 5 minutes -> next SOS creates a new one
                async with session_maker() as db:
                    inc = await db.get(Incident, id1)
                    assert inc.lat == pytest.approx(29.9235)
                    assert inc.lon == pytest.approx(78.0055)
                    inc.created_at = utc_now() - timedelta(minutes=6)
                    await db.commit()

                r3 = await client.post(
                    "/sos",
                    json={"chat_id": "dedupe-chat", "lat": 29.9245, "lon": 78.0045},
                )
                assert r3.status_code == 200
                assert r3.json()["incident_id"] > id1
    finally:
        ratelimit.reset_all()
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_cancel_sos_web_and_telegram():
    from app import ratelimit
    from app.adapters import telegram as tg_adapter
    from app.chat.sessions import session_store

    ratelimit.reset_all()
    session_store.clear()
    engine, session_maker = await _setup_test_db()

    async def override_get_db():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            with patch("app.routers.sos.sim_engine.broadcast_incident", new=AsyncMock()):
                created = await client.post(
                    "/sos",
                    json={"chat_id": "web-cancel", "lat": 29.9245, "lon": 78.0045},
                )
            inc_id = created.json()["incident_id"]
            assert inc_id is not None

            # "cancel alerts" remains unsubscribe, exact "CANCEL" cancels SOS
            unsub = await client.post(
                "/chat",
                json={"chat_id": "web-cancel", "text": "cancel alerts"},
            )
            assert "unsubscribed" in unsub.json()["text"].lower()

            async with session_maker() as db:
                assert (await db.get(Incident, inc_id)).status == "open"

            cancel_resp = await client.post(
                "/chat",
                json={"chat_id": "web-cancel", "text": "CANCEL"},
            )
            assert cancel_resp.status_code == 200
            assert cancel_resp.json()["text"] == "SOS cancelled"

            async with session_maker() as db:
                assert (await db.get(Incident, inc_id)).status == "cancelled"

        # Telegram pin -> creates SOS, then "cancel" -> cancels it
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
             patch("telegram.ext.Application", fake_app_cls), \
             patch("app.database.AsyncSessionLocal", session_maker), \
             patch("app.routers.sos.sim_engine.broadcast_incident", new=AsyncMock()):
            task = asyncio.create_task(tg_adapter.run_polling())
            try:
                while not handlers:
                    await asyncio.sleep(0.01)
                generic_handler = handlers[-1].callback
                replies = []

                async def fake_reply(msg, **kwargs):
                    replies.append(msg)

                pin_update = SimpleNamespace(
                    effective_chat=SimpleNamespace(id=555666),
                    effective_user=SimpleNamespace(username="pilgrim"),
                    message=SimpleNamespace(
                        text=None,
                        location=SimpleNamespace(latitude=29.9245, longitude=78.0045),
                        reply_text=fake_reply,
                    ),
                    effective_message=None,
                )
                await generic_handler(pin_update, None)

                async with session_maker() as db:
                    rows = (
                        await db.execute(select(Incident).where(Incident.chat_id == "555666"))
                    ).scalars().all()
                    assert len(rows) == 1
                    assert rows[0].status == "open"

                cancel_update = SimpleNamespace(
                    effective_chat=SimpleNamespace(id=555666),
                    effective_user=SimpleNamespace(username="pilgrim"),
                    message=SimpleNamespace(
                        text="CANCEL",
                        location=None,
                        reply_text=fake_reply,
                    ),
                    effective_message=None,
                )
                await generic_handler(cancel_update, None)
                assert replies[-1] == "SOS cancelled"

                async with session_maker() as db:
                    rows = (
                        await db.execute(select(Incident).where(Incident.chat_id == "555666"))
                    ).scalars().all()
                    assert len(rows) == 1
                    assert rows[0].status == "cancelled"
            finally:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
    finally:
        ratelimit.reset_all()
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_rate_limits_429():
    from app import ratelimit
    from app.chat.sessions import session_store

    ratelimit.reset_all()
    session_store.clear()
    engine, session_maker = await _setup_test_db()

    async def override_get_db():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = httpx.ASGITransport(app=app, client=("10.0.0.10", 12345))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # /chat: 30/min per IP -> 31st returns 429
            for i in range(30):
                r = await client.post("/chat", json={"chat_id": "rl-chat", "text": "/menu"})
                assert r.status_code == 200, f"Unexpected status on chat #{i + 1}: {r.status_code}"
            r31 = await client.post("/chat", json={"chat_id": "rl-chat", "text": "/menu"})
            assert r31.status_code == 429

            # /report: 30/min per IP -> 31st returns 429 (separate bucket from /chat)
            report_payload = {
                "type": "lost",
                "reporter_chat_id": "rl-reporter",
                "name": "Person",
                "zone_id": "har-ki-pauri",
            }
            for i in range(30):
                r = await client.post("/report", json=report_payload)
                assert r.status_code == 200, f"Unexpected status on report #{i + 1}: {r.status_code}"
            r31_rep = await client.post("/report", json=report_payload)
            assert r31_rep.status_code == 429

            # /sos: 5/min per chat_id -> 6th for same chat_id returns 429, other chat_id succeeds
            with patch("app.routers.sos.sim_engine.broadcast_incident", new=AsyncMock()):
                for i in range(5):
                    r = await client.post(
                        "/sos",
                        json={"chat_id": "rl-sos-1", "lat": 29.9245, "lon": 78.0045},
                    )
                    assert r.status_code == 200
                r6 = await client.post(
                    "/sos",
                    json={"chat_id": "rl-sos-1", "lat": 29.9245, "lon": 78.0045},
                )
                assert r6.status_code == 429

                r_other = await client.post(
                    "/sos",
                    json={"chat_id": "rl-sos-2", "lat": 29.9245, "lon": 78.0045},
                )
                assert r_other.status_code == 200

        # Another IP can still call /chat
        other_transport = httpx.ASGITransport(app=app, client=("10.0.0.11", 12345))
        async with httpx.AsyncClient(transport=other_transport, base_url="http://test") as other_client:
            r_ip2 = await other_client.post("/chat", json={"chat_id": "rl-chat-2", "text": "/menu"})
            assert r_ip2.status_code == 200
    finally:
        ratelimit.reset_all()
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_cors_origins_and_credentials():
    assert Settings().cors_origins == "http://localhost:5173"
    assert Settings(cors_origins="https://a.example, https://b.example").cors_origin_list == [
        "https://a.example",
        "https://b.example",
    ]

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        allowed = await client.options(
            "/health",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert allowed.headers.get("access-control-allow-credentials") != "true"

        disallowed = await client.options(
            "/health",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert disallowed.headers.get("access-control-allow-origin") is None
