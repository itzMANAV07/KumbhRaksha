"""End-to-end API integration tests against a temporary SQLite DATABASE_URL."""
import json
import pathlib

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import ratelimit
from app.chat.sessions import session_store
from app.config import settings
from app.database import Base, get_db
from app.main import _seed_facilities, _seed_zones, app
from app.models import Facility, Incident, Zone
from app.sim import engine as sim_engine

FACILITIES_JSON = pathlib.Path(__file__).resolve().parents[2] / "data" / "facilities.json"


@pytest.mark.asyncio
async def test_api_end_to_end_flows(tmp_path, monkeypatch):
    db_file = tmp_path / "api_test.db"
    temp_db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", temp_db_url)
    monkeypatch.setattr(settings, "database_url", temp_db_url)
    monkeypatch.setattr(settings, "operator_api_key", "test-op-key")
    monkeypatch.setattr(settings, "demo_mode", False)

    ratelimit.reset_all()
    session_store.clear()

    engine = create_async_engine(temp_db_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    async with session_maker() as db:
        await _seed_zones(db)
        await _seed_facilities(db)
        from sqlalchemy import select
        zones = (await db.execute(select(Zone))).scalars().all()
        sim_engine.zone_state.clear()
        sim_engine.init_from_zones([
            {
                "id": z.id,
                "name": z.name,
                "area_m2": z.area_m2,
                "capacity_assumed": z.capacity_assumed,
                "adjacency": z.adjacency,
            }
            for z in zones
        ])

    async def override_get_db():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = httpx.ASGITransport(app=app, client=("10.1.2.3", 5000))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. /health and /zones
            health_resp = await client.get("/health")
            assert health_resp.status_code == 200
            assert health_resp.json() == {"status": "ok"}

            zones_resp = await client.get("/zones")
            assert zones_resp.status_code == 200
            zones_list = zones_resp.json()
            assert len(zones_list) == 6

            zone_at_resp = await client.get("/zones/at", params={"lat": 29.9251, "lon": 78.0035})
            assert zone_at_resp.status_code == 200
            assert zone_at_resp.json()["id"] == "har-ki-pauri"

            # 2. /sos type filter (toilet-ggu-1 coordinates -> emergency facility), dedupe, cancel
            facilities = json.loads(FACILITIES_JSON.read_text(encoding="utf-8"))["facilities"]
            toilet = next(f for f in facilities if f["id"] == "toilet-ggu-1")

            sos_r1 = await client.post(
                "/sos",
                json={"chat_id": "api-sos-1", "lat": toilet["lat"], "lon": toilet["lon"]},
            )
            assert sos_r1.status_code == 200
            inc1_id = sos_r1.json()["incident_id"]
            assert inc1_id is not None

            # Dedupe within 5 minutes updates existing incident instead of creating a duplicate
            sos_r2 = await client.post(
                "/sos",
                json={"chat_id": "api-sos-1", "lat": 29.9251, "lon": 78.0035},
            )
            assert sos_r2.status_code == 200
            assert sos_r2.json()["incident_id"] == inc1_id

            async with session_maker() as db:
                inc_row = await db.get(Incident, inc1_id)
                assert inc_row is not None
                assert inc_row.nearest_facility_id != "toilet-ggu-1"
                fac = await db.get(Facility, inc_row.nearest_facility_id)
                assert fac is not None and fac.type in ("medical", "hospital", "police")
                assert inc_row.lat == pytest.approx(29.9251)

            # Cancel via /chat
            cancel_resp = await client.post(
                "/chat",
                json={"chat_id": "api-sos-1", "text": "CANCEL"},
            )
            assert cancel_resp.status_code == 200
            assert cancel_resp.json()["text"] == "SOS cancelled"

            # 3. /incidents without key (503 / 401) and with valid key (200)
            monkeypatch.setattr(settings, "operator_api_key", "")
            assert (await client.get("/incidents")).status_code == 503

            monkeypatch.setattr(settings, "operator_api_key", "test-op-key")
            assert (await client.get("/incidents")).status_code == 401
            assert (
                await client.get("/incidents", headers={"X-Operator-Key": "wrong"})
            ).status_code == 401

            inc_list = await client.get("/incidents", headers={"X-Operator-Key": "test-op-key"})
            assert inc_list.status_code == 200
            item = next(i for i in inc_list.json() if i["id"] == inc1_id)
            assert item["status"] == "cancelled"
            assert "chat_id" not in item and len(item["chat_ref"]) == 8

            # 4. Report create + claim token flow
            lost_resp = await client.post(
                "/report",
                json={
                    "type": "lost",
                    "reporter_chat_id": "api-rep-lost",
                    "name": "Meera",
                    "age": 7,
                    "gender": "female",
                    "clothing_color": "maroon",
                    "clothing_garment": "kurta-pajama",
                    "zone_id": "har-ki-pauri",
                    "contact_phone": "9998887776",
                },
            )
            assert lost_resp.status_code == 200
            lost_id = lost_resp.json()["report_id"]
            claim_token = lost_resp.json()["claim_token"]

            found_resp = await client.post(
                "/report",
                json={
                    "type": "found",
                    "reporter_chat_id": "api-rep-found",
                    "name": "Meera",
                    "age": 7,
                    "gender": "female",
                    "clothing_color": "red",
                    "clothing_garment": "kurta",
                    "zone_id": "har-ki-pauri",
                },
            )
            assert found_resp.status_code == 200
            found_id = found_resp.json()["report_id"]

            assert (await client.get(f"/matches/{lost_id}")).status_code == 401
            assert (
                await client.get(f"/matches/{lost_id}", headers={"X-Claim-Token": "BADTOKEN00"})
            ).status_code == 403

            match_resp = await client.get(
                f"/matches/{lost_id}",
                headers={"X-Claim-Token": claim_token},
            )
            assert match_resp.status_code == 200
            matches = match_resp.json()
            assert len(matches) == 1
            assert matches[0]["found_report_id"] == found_id
            assert matches[0]["score"] >= 0.6

            # 5. Validation 422
            assert (
                await client.post(
                    "/report",
                    json={"type": "lost", "reporter_chat_id": "api-r", "zone_id": "no-such-zone"},
                )
            ).status_code == 422
            assert (
                await client.post(
                    "/chat",
                    json={"chat_id": "bad id!", "text": "hello"},
                )
            ).status_code == 422
            assert (
                await client.post(
                    "/sim/scenario",
                    headers={"X-Operator-Key": "test-op-key"},
                    json={"scenario": "invalid_scenario"},
                )
            ).status_code == 422

            # 6. Rate limit 429 on /sos (5/min per chat_id -> 6th fails)
            for _ in range(5):
                r = await client.post(
                    "/sos",
                    json={"chat_id": "api-rl-chat", "lat": 29.9251, "lon": 78.0035},
                )
                assert r.status_code == 200
            r6 = await client.post(
                "/sos",
                json={"chat_id": "api-rl-chat", "lat": 29.9251, "lon": 78.0035},
            )
            assert r6.status_code == 429
    finally:
        ratelimit.reset_all()
        session_store.clear()
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


@pytest.mark.asyncio
async def test_intent_gemini_google_genai_allowlist_and_guards(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import MagicMock, patch
    from app.chat import intent

    calls = []

    class FakeModels:
        def __init__(self, response_text: str):
            self.response_text = response_text

        def generate_content(self, *, model: str, contents: str):
            calls.append((model, contents))
            return SimpleNamespace(text=self.response_text)

    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")

    # 1. Valid allowlisted intent calls google-genai with supported model & stripped digits
    with patch(
        "google.genai.Client",
        side_effect=lambda api_key: SimpleNamespace(
            models=FakeModels('{"intent": "crowd_status", "zone_id": null, "language": "en"}')
        ),
    ):
        res = await intent.classify("tell me about gate 123 conditions right now")
    assert res == "crowd_status"
    assert len(calls) == 1
    assert calls[0][0] == intent.GEMINI_MODEL
    assert "123" not in calls[0][1]

    # 2. Disallowed intent or invalid JSON from LLM falls back to menu
    with patch(
        "google.genai.Client",
        side_effect=lambda api_key: SimpleNamespace(
            models=FakeModels('{"intent": "drop_all_tables", "zone_id": null, "language": "en"}')
        ),
    ):
        assert await intent.classify("some ambiguous phrase") == "menu"

    with patch(
        "google.genai.Client",
        side_effect=lambda api_key: SimpleNamespace(models=FakeModels("not-json")),
    ):
        assert await intent.classify("some ambiguous phrase") == "menu"

    # 3. SOS and lost-and-found messages NEVER invoke Gemini even with GEMINI_API_KEY set
    calls.clear()
    with patch("google.genai.Client", MagicMock(side_effect=AssertionError("LLM must not be called"))):
        assert await intent.classify("help") == "sos"
        assert await intent.classify("passport lost") == "menu"
        assert await intent.classify("my child is missing") == "lost_person"
    assert calls == []

