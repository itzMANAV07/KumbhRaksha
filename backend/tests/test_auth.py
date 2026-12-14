"""Regression tests for operator authentication and incident privacy (Task 6)."""
import asyncio
import hashlib
import json
import pathlib
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import Facility, Incident, Zone
from app.risk import ZoneState, update_state
from app.routers.sos import _handle_sos
from app.sim import engine as sim_engine

ZONES_GEOJSON = pathlib.Path(__file__).resolve().parents[2] / "data" / "zones.geojson"
FACILITIES_JSON = pathlib.Path(__file__).resolve().parents[2] / "data" / "facilities.json"


async def _make_test_db():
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
    return engine, session_maker


@pytest.mark.asyncio
async def test_operator_auth_on_incidents_and_sim_routes(monkeypatch):
    from app import auth as _auth  # noqa: F401 - verifies module exists

    engine, session_maker = await _make_test_db()
    saved_states = dict(sim_engine.zone_state)
    saved_seeds = dict(sim_engine._seed_counts)

    async def override_get_db():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        async with session_maker() as db:
            inc = Incident(
                chat_id="secret-telegram-user-42",
                lat=29.9250,
                lon=78.0035,
                nearest_facility_id="med-hkp-1",
                status="open",
            )
            db.add(inc)
            await db.commit()
            await db.refresh(inc)
            inc_id = inc.id

        sim_engine.zone_state.clear()
        sim_engine._seed_counts.clear()
        st = ZoneState(zone_id="har-ki-pauri", count=1200, count_prev=1200, area_m2=12000.0)
        update_state(st)
        sim_engine.zone_state["har-ki-pauri"] = st
        sim_engine._seed_counts["har-ki-pauri"] = 1200

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. No operator key configured -> 503 (never open access)
            monkeypatch.setattr(settings, "operator_api_key", "")
            monkeypatch.setattr(settings, "demo_mode", False)
            assert (await client.get("/config")).json() == {"demo_mode": False}

            assert (await client.get("/incidents")).status_code == 503
            assert (await client.get("/incidents", headers={"X-Operator-Key": "anything"})).status_code == 503
            assert (await client.patch(f"/incidents/{inc_id}", json={"status": "acknowledged"})).status_code == 503
            assert (await client.post("/sim/scenario", json={"scenario": "calm"})).status_code == 503
            assert (await client.post("/sim/reset")).status_code == 503

            # 2. Wrong or missing key -> 401
            monkeypatch.setattr(settings, "operator_api_key", "op-secret-key")
            assert (await client.get("/incidents")).status_code == 401
            assert (await client.get("/incidents", headers={"X-Operator-Key": "wrong"})).status_code == 401
            assert (await client.patch(
                f"/incidents/{inc_id}",
                json={"status": "acknowledged"},
                headers={"X-Operator-Key": "wrong"},
            )).status_code == 401
            assert (await client.post(
                "/sim/scenario",
                json={"scenario": "calm"},
                headers={"X-Operator-Key": "wrong"},
            )).status_code == 401
            assert (await client.post("/sim/reset", headers={"X-Operator-Key": "wrong"})).status_code == 401

            # 3. Right key -> 200 and chat_ref replaces chat_id
            r_list = await client.get("/incidents", headers={"X-Operator-Key": "op-secret-key"})
            assert r_list.status_code == 200
            items = r_list.json()
            assert len(items) == 1
            assert "chat_id" not in items[0]
            expected_ref = hashlib.sha256(b"secret-telegram-user-42").hexdigest()[:8]
            assert items[0]["chat_ref"] == expected_ref

            # PATCH accepts acknowledged, resolved, cancelled; rejects invalid
            assert (await client.patch(
                f"/incidents/{inc_id}",
                json={"status": "cancelled"},
                headers={"X-Operator-Key": "op-secret-key"},
            )).status_code == 200
            assert (await client.patch(
                f"/incidents/{inc_id}",
                json={"status": "bogus"},
                headers={"X-Operator-Key": "op-secret-key"},
            )).status_code == 422

            assert (await client.post(
                "/sim/scenario",
                json={"scenario": "calm"},
                headers={"X-Operator-Key": "op-secret-key"},
            )).status_code == 200
            assert (await client.post(
                "/sim/reset",
                headers={"X-Operator-Key": "op-secret-key"},
            )).status_code == 200

            # 4. demo_mode=True allows /sim/* without key, still protects /incidents
            monkeypatch.setattr(settings, "demo_mode", True)
            assert (await client.get("/config")).json() == {"demo_mode": True}
            assert (await client.post("/sim/scenario", json={"scenario": "calm"})).status_code == 200
            assert (await client.post("/sim/reset")).status_code == 200
            assert (await client.get("/incidents")).status_code == 401
    finally:
        app.dependency_overrides.pop(get_db, None)
        sim_engine.zone_state.clear()
        sim_engine.zone_state.update(saved_states)
        sim_engine._seed_counts.clear()
        sim_engine._seed_counts.update(saved_seeds)
        await engine.dispose()


@pytest.mark.asyncio
async def test_sse_incident_payload_redacts_chat_id_and_coordinates():
    saved_subs = list(sim_engine._subscribers)
    q: asyncio.Queue = asyncio.Queue()
    sim_engine._subscribers.append(q)
    try:
        await sim_engine.broadcast_incident({
            "id": 99,
            "zone_id": "har-ki-pauri",
            "status": "open",
            "created_at": "2026-12-13T12:00:00",
            "chat_id": "private-chat-id",
            "lat": 29.925,
            "lon": 78.003,
            "facility_name": "Medical Post",
        })
        raw = q.get_nowait()
        payload = json.loads(raw)
        assert payload["type"] == "incident"
        inc = payload["incident"]
        assert set(inc.keys()) == {"id", "zone_id", "status", "created_at"}
        assert "chat_id" not in inc
        assert "lat" not in inc
        assert "lon" not in inc
    finally:
        if q in sim_engine._subscribers:
            sim_engine._subscribers.remove(q)
        sim_engine._subscribers[:] = saved_subs


@pytest.mark.asyncio
async def test_handle_sos_sse_and_public_incidents_summary(monkeypatch):
    engine, session_maker = await _make_test_db()

    async def override_get_db():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(settings, "operator_api_key", "")
    try:
        async with session_maker() as db:
            # User inside ganga-ghat-upper (next to toilet-ggu-1)
            with patch("app.routers.sos.sim_engine.broadcast_incident", new=AsyncMock()) as mock_bcast:
                await _handle_sos("tg-private-1", 29.9268, 78.0025, "en", False, db)
                mock_bcast.assert_awaited_once()
                bcast_arg = mock_bcast.call_args.args[0]
                assert set(bcast_arg.keys()) == {"id", "zone_id", "status", "created_at"}
                assert bcast_arg["zone_id"] == "ganga-ghat-upper"
                assert "chat_id" not in bcast_arg
                assert "lat" not in bcast_arg
                assert "lon" not in bcast_arg

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/incidents/summary")
            assert resp.status_code == 200
            data = resp.json()
            assert data["total"] == 1
            assert data["by_status"]["open"] == 1
            raw_text = json.dumps(data)
            assert "lat" not in raw_text
            assert "lon" not in raw_text
            assert "chat_id" not in raw_text
            assert "chat_ref" not in raw_text
            zone_entry = next(z for z in data["zones"] if z["zone_id"] == "ganga-ghat-upper")
            assert zone_entry["open"] == 1
            assert zone_entry["total"] == 1
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()
