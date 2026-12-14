"""Regression tests for live telemetry overrides, 60s expiry, SSE data_source, and zone validation (Task 16)."""
import asyncio
import json
import pathlib
from datetime import timedelta

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import Zone, utc_now
from app.sim import engine as sim_engine

ZONES_GEOJSON = pathlib.Path(__file__).resolve().parents[2] / "data" / "zones.geojson"


def _load_features() -> list[dict]:
    return json.loads(ZONES_GEOJSON.read_text(encoding="utf-8"))["features"]


async def _setup_telemetry_app(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    features = _load_features()
    async with session_maker() as db:
        for feat in features:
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

    sim_engine.zone_state.clear()
    sim_engine._seed_counts.clear()
    sim_engine._subscribers.clear()
    sim_engine.init_from_zones([f["properties"] for f in features])
    monkeypatch.setattr(settings, "operator_api_key", "op-secret")

    async def override_get_db():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    return engine


@pytest.mark.asyncio
async def test_telemetry_requires_operator_key_and_rejects_unknown_zone(monkeypatch):
    engine = await _setup_telemetry_app(monkeypatch)
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            payload = {"zone_id": "har-ki-pauri", "count": 5000, "source": "camera"}

            monkeypatch.setattr(settings, "operator_api_key", "")
            assert (await client.post("/telemetry", json=payload)).status_code == 503

            monkeypatch.setattr(settings, "operator_api_key", "op-secret")
            assert (
                await client.post("/telemetry", headers={"X-Operator-Key": "wrong"}, json=payload)
            ).status_code == 401

            # Unknown zone_id rejected (422)
            bad_zone = await client.post(
                "/telemetry",
                headers={"X-Operator-Key": "op-secret"},
                json={"zone_id": "unknown-zone", "count": 500, "source": "gate"},
            )
            assert bad_zone.status_code == 422

            # Invalid count / source rejected (422)
            assert (
                await client.post(
                    "/telemetry",
                    headers={"X-Operator-Key": "op-secret"},
                    json={"zone_id": "har-ki-pauri", "count": -1, "source": "gate"},
                )
            ).status_code == 422
            assert (
                await client.post(
                    "/telemetry",
                    headers={"X-Operator-Key": "op-secret"},
                    json={"zone_id": "har-ki-pauri", "count": 100, "source": "drone"},
                )
            ).status_code == 422
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_telemetry_overrides_sim_and_emits_data_source_then_expires(monkeypatch):
    engine = await _setup_telemetry_app(monkeypatch)
    q = asyncio.Queue()
    sim_engine._subscribers.append(q)
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            await sim_engine.set_scenario("peak_snan_morning")
            while not q.empty():
                q.get_nowait()

            live_count = 36000  # 3.0 p/m2 (orange) on har-ki-pauri (12000 m2)
            resp = await client.post(
                "/telemetry",
                headers={"X-Operator-Key": "op-secret"},
                json={"zone_id": "har-ki-pauri", "count": live_count, "source": "camera"},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["data_source"] == "live"
            assert body["count"] == live_count

            state = sim_engine.zone_state["har-ki-pauri"]
            assert state.data_source == "live"
            assert state.live_updated_at is not None
            assert state.count == live_count
            assert state.level == "orange"

            # Next sim tick keeps live count & data_source='live' while under 60 s old
            await sim_engine.tick()
            assert sim_engine.zone_state["har-ki-pauri"].count == live_count
            assert sim_engine.zone_state["har-ki-pauri"].data_source == "live"

            # Verify SSE zone payload includes data_source
            events = []
            while not q.empty():
                events.append(json.loads(q.get_nowait()))
            tick_ev = next(e for e in events if e["type"] == "tick")
            hkp_ev = next(z for z in tick_ev["zones"] if z["zone_id"] == "har-ki-pauri")
            other_ev = next(z for z in tick_ev["zones"] if z["zone_id"] == "moti-bazaar")
            assert hkp_ev["data_source"] == "live"
            assert other_ev["data_source"] == "sim"

            # Age live_updated_at past 60 s -> next tick expires live override and resumes sim
            state.live_updated_at = utc_now() - timedelta(seconds=61)
            await sim_engine.tick()
            assert state.data_source == "sim"
            assert state.live_updated_at is None
            assert state.count != live_count
    finally:
        sim_engine._subscribers.clear()
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()
