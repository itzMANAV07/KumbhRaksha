"""Regression tests for point-in-polygon zone lookup, GET /zones/at, and chat lat/lon (Task 14)."""
import json
import pathlib

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.chat.sessions import session_store
from app.database import Base, get_db
from app.main import app
from app.models import Zone
from app.risk import ZoneState, suggest_divert, update_state
from app.sim import engine as sim_engine

ZONES_GEOJSON = pathlib.Path(__file__).resolve().parents[2] / "data" / "zones.geojson"


def _load_geojson_features() -> list[dict]:
    return json.loads(ZONES_GEOJSON.read_text(encoding="utf-8"))["features"]


def test_zone_for_point_scans_every_zone_bbox_and_50km_away_returns_none():
    from app.geo import point_in_geometry, zone_for_point

    features = _load_geojson_features()
    assert len(features) == 6

    for feat in features:
        zone_id = feat["properties"]["id"]
        ring = feat["geometry"]["coordinates"][0]
        lons = [pt[0] for pt in ring]
        lats = [pt[1] for pt in ring]
        min_lon, max_lon = min(lons), max(lons)
        min_lat, max_lat = min(lats), max(lats)

        exclusive_hits = 0
        steps = 10
        for i in range(1, steps):
            for j in range(1, steps):
                lat = min_lat + (max_lat - min_lat) * (i / steps)
                lon = min_lon + (max_lon - min_lon) * (j / steps)
                in_this = point_in_geometry(lat, lon, feat["geometry"])
                in_other = any(
                    other["properties"]["id"] != zone_id
                    and point_in_geometry(lat, lon, other["geometry"])
                    for other in features
                )
                if in_this and not in_other:
                    exclusive_hits += 1
                    matched = zone_for_point(lat, lon, features)
                    assert matched is not None
                    assert matched["properties"]["id"] == zone_id
        assert exclusive_hits > 0, f"No unique interior grid point found for {zone_id}"

    # ~50 km north of Haridwar (~0.45 deg latitude) -> outside all zones
    assert zone_for_point(29.925 + 0.45, 78.005, features) is None


@pytest.mark.asyncio
async def test_zones_at_endpoint_and_404_outside():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    features = _load_geojson_features()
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
    sim_engine.init_from_zones([f["properties"] for f in features])
    sim_engine.zone_state["har-ki-pauri"].count = 36000
    update_state(sim_engine.zone_state["har-ki-pauri"])

    async def override_get_db():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Inside Har Ki Pauri ([78.0022..78.0048], [29.9244..29.9258])
            resp = await client.get("/zones/at", params={"lat": 29.9251, "lon": 78.0035})
            assert resp.status_code == 200
            data = resp.json()
            assert data["id"] == "har-ki-pauri"
            assert data["count"] == 36000
            assert data["level"] == "orange"

            # Outside all zones (50 km away) -> 404
            far_resp = await client.get("/zones/at", params={"lat": 30.375, "lon": 78.005})
            assert far_resp.status_code == 404

            # Verify existing /zones/{zone_id} still works properly
            single_resp = await client.get("/zones/brahmakund")
            assert single_resp.status_code == 200
            assert (await client.get("/zones/unknown-zone")).status_code == 404
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


@pytest.mark.asyncio
async def test_chat_service_uses_user_lat_lon_instead_of_most_crowded():
    from app.chat import service

    session_store.clear()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    features = _load_geojson_features()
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
    sim_engine.init_from_zones([f["properties"] for f in features])
    # Make Har Ki Pauri the most crowded (4.5 p/m2 RED), while Brahmakund is 3.0 p/m2 ORANGE -> divert to Subhash Ghat
    sim_engine.zone_state["har-ki-pauri"].count = 54000
    sim_engine.zone_state["brahmakund"].count = 24000
    sim_engine.zone_state["subhash-ghat"].count = 5000
    for st in sim_engine.zone_state.values():
        update_state(st)
    for zid, st in sim_engine.zone_state.items():
        st.divert_to = suggest_divert(zid, sim_engine.zone_state)

    try:
        async with session_maker() as db:
            # User inside Brahmakund ([78.0048..78.0068], [29.9244..29.9256])
            crowd_reply = await service.handle_message(
                chat_id="geo-user-1",
                text="How is the crowd?",
                lat=29.9250,
                lon=78.0058,
                channel="web",
                db=db,
                language="en",
            )
            assert "Brahmakund" in crowd_reply.text
            assert "Har Ki Pauri" not in crowd_reply.text

            divert_reply = await service.handle_message(
                chat_id="geo-user-1",
                text="Where should I go to avoid crowd?",
                lat=29.9250,
                lon=78.0058,
                channel="web",
                db=db,
                language="en",
            )
            assert "Brahmakund" in divert_reply.text
            assert "Subhash Ghat" in divert_reply.text
    finally:
        session_store.clear()
        await engine.dispose()
