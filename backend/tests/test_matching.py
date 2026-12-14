"""Tests for lost-and-found matching (M5)."""
import json
import pathlib
from datetime import timedelta

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.clock import utc_now
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.matching import clothing_match, age_match, location_proximity, time_proximity, score_pair, find_matches
from app.models import LostReport, Zone

ADJ = {"zone_a": ["zone_b"], "zone_b": ["zone_a"]}
ZONES_GEOJSON = pathlib.Path(__file__).resolve().parents[2] / "data" / "zones.geojson"


def make_report(**kwargs):
    base = {
        "id": 1, "type": "found", "reporter_chat_id": "x",
        "name": None, "age": None, "clothing_color": None,
        "clothing_garment": None, "zone_id": None,
        "reported_at": utc_now(), "status": "open",
    }
    base.update(kwargs)
    return base

def test_clothing_exact_match():
    assert clothing_match("red", "kurta", "red", "kurta") == 1.0

def test_clothing_colour_only():
    assert clothing_match("red", "kurta", "red", "saree") == 0.5

def test_clothing_no_match():
    assert clothing_match("red", "kurta", "blue", "saree") == 0.0

def test_age_exact():
    assert age_match(8, 9) == 1.0

def test_age_far():
    assert age_match(8, 20) == pytest.approx(0.0)

def test_location_same_zone():
    assert location_proximity("zone_a", "zone_a", ADJ) == 1.0

def test_location_adjacent():
    assert location_proximity("zone_a", "zone_b", ADJ) == 0.5

def test_time_within_hour():
    now = utc_now()
    assert time_proximity(now, now) == 1.0

def test_score_good_pair():
    lost = make_report(type="lost", age=8, clothing_color="red",
                       clothing_garment="kurta", zone_id="zone_a")
    found = make_report(type="found", age=9, clothing_color="red",
                        clothing_garment="kurta", zone_id="zone_a")
    score, _ = score_pair(lost, found, ADJ)
    assert score >= 0.6

def test_score_bad_pair():
    lost = make_report(type="lost", age=8, clothing_color="red",
                       clothing_garment="kurta", zone_id="zone_a")
    found = make_report(type="found", age=60, clothing_color="blue",
                        clothing_garment="saree", zone_id="zone_b",
                        reported_at=utc_now() - timedelta(hours=10))
    score, _ = score_pair(lost, found, ADJ)
    assert score < 0.6


@pytest.mark.asyncio
async def test_lost_found_claim_token_operator_confirm_and_phone_privacy(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    zones_raw = json.loads(ZONES_GEOJSON.read_text(encoding="utf-8"))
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
        await db.commit()

    async def override_get_db():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Public /reports/lost/open endpoint must be removed
            assert (await client.get("/reports/lost/open")).status_code == 404

            # 2. Submit a lost report with optional contact_phone
            r_lost = await client.post("/report", json={
                "type": "lost",
                "reporter_chat_id": "web-lost-1",
                "name": "Aarav",
                "age": 8,
                "clothing_color": "red",
                "clothing_garment": "kurta",
                "zone_id": "har-ki-pauri",
                "contact_phone": "9876543210",
            })
            assert r_lost.status_code == 200
            lost_data = r_lost.json()
            lost_id = lost_data["report_id"]
            claim_token = lost_data["claim_token"]
            assert isinstance(claim_token, str) and len(claim_token) == 10
            assert "9876543210" not in r_lost.text
            assert "matched_lost_report_id" not in lost_data

            # 3. Submitting a found report (even with matched_lost_report_id) must NOT resolve the lost report
            r_found = await client.post("/report", json={
                "type": "found",
                "reporter_chat_id": "web-found-1",
                "name": "Aarav",
                "age": 8,
                "clothing_color": "red",
                "clothing_garment": "kurta",
                "zone_id": "har-ki-pauri",
                "matched_lost_report_id": lost_id,
            })
            assert r_found.status_code == 200
            found_id = r_found.json()["report_id"]

            async with session_maker() as db:
                lost_row = await db.get(LostReport, lost_id)
                assert lost_row is not None and lost_row.status == "open"

            # 4. GET /matches/{report_id} requires X-Claim-Token or X-Operator-Key
            monkeypatch.setattr(settings, "operator_api_key", "op-secret")
            assert (await client.get(f"/matches/{lost_id}")).status_code in (401, 403)
            assert (await client.get(
                f"/matches/{lost_id}", headers={"X-Claim-Token": "WRONGCODE1"}
            )).status_code in (401, 403)

            r_match_token = await client.get(
                f"/matches/{lost_id}", headers={"X-Claim-Token": claim_token}
            )
            assert r_match_token.status_code == 200
            assert len(r_match_token.json()) == 1
            assert r_match_token.json()[0]["found_report_id"] == found_id
            assert "9876543210" not in r_match_token.text

            r_match_op = await client.get(
                f"/matches/{lost_id}", headers={"X-Operator-Key": "op-secret"}
            )
            assert r_match_op.status_code == 200
            assert len(r_match_op.json()) == 1

            # 5. Operator-only GET /reports exposes contact_phone; unauthenticated blocked
            monkeypatch.setattr(settings, "operator_api_key", "")
            assert (await client.get("/reports")).status_code == 503
            monkeypatch.setattr(settings, "operator_api_key", "op-secret")
            assert (await client.get("/reports")).status_code == 401
            r_reports = await client.get("/reports", headers={"X-Operator-Key": "op-secret"})
            assert r_reports.status_code == 200
            lost_item = next(item for item in r_reports.json() if item["id"] == lost_id)
            assert lost_item["contact_phone"] == "9876543210"
            assert "claim_token" not in r_reports.text

            # 6. POST /matches/{found_id}/confirm is operator-only & validates IDs/types
            assert (await client.post(
                f"/matches/{found_id}/confirm", json={"lost_report_id": lost_id}
            )).status_code == 401
            assert (await client.post(
                f"/matches/{lost_id}/confirm",
                json={"lost_report_id": found_id},
                headers={"X-Operator-Key": "op-secret"},
            )).status_code == 400
            assert (await client.post(
                f"/matches/{found_id}/confirm",
                json={"lost_report_id": 999999},
                headers={"X-Operator-Key": "op-secret"},
            )).status_code == 404

            r_confirm = await client.post(
                f"/matches/{found_id}/confirm",
                json={"lost_report_id": lost_id, "note": "Verified ID at help point"},
                headers={"X-Operator-Key": "op-secret"},
            )
            assert r_confirm.status_code == 200

            async with session_maker() as db:
                assert (await db.get(LostReport, lost_id)).status == "resolved"
                assert (await db.get(LostReport, found_id)).status == "resolved"
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


def test_six_vs_six_different_clothing_below_threshold():
    now = utc_now()
    lost = make_report(
        id=1, type="lost", age=6, clothing_color="red", clothing_garment="kurta",
        zone_id="zone_a", reported_at=now,
    )
    found = make_report(
        id=2, type="found", age=6, clothing_color="blue", clothing_garment="saree",
        zone_id="zone_a", reported_at=now,
    )
    score, breakdown = score_pair(lost, found, ADJ)
    assert breakdown["clothing_match"] == 0.0
    assert score < 0.6
    # Even if gender and height also match, find_matches requires clothing_match > 0
    lost_full = {**lost, "gender": "male", "height_band": "child_small"}
    found_full = {**found, "gender": "male", "height_band": "child_small"}
    assert find_matches(lost_full, [found_full], ADJ) == []


def test_maroon_vs_red_and_hindi_synonyms_pass_clothing_check():
    from app.matching_norm import normalize_color, normalize_garment

    assert normalize_color("  Maroon ") == "red"
    assert normalize_color("लाल") == "red"
    assert normalize_garment("Kurta-Pajama") == "kurta"
    assert normalize_garment("साड़ी") == "saree"

    assert clothing_match("maroon", "kurta-pajama", "red", "kurta") == 1.0
    assert clothing_match("लाल", "साड़ी", "crimson", "sari") == 1.0
    assert clothing_match("maroon", "kurta", "RED", "saree") == 0.5


def test_gender_mismatch_scores_zero():
    now = utc_now()
    lost = make_report(
        id=1, type="lost", age=6, gender="male", clothing_color="red",
        clothing_garment="kurta", zone_id="zone_a", reported_at=now,
    )
    found_diff = make_report(
        id=2, type="found", age=6, gender="female", clothing_color="red",
        clothing_garment="kurta", zone_id="zone_a", reported_at=now,
    )
    score, _ = score_pair(lost, found_diff, ADJ)
    assert score == 0.0
    assert find_matches(lost, [found_diff], ADJ) == []

    # Unknown gender does not trigger mismatch zeroing
    found_unknown = {**found_diff, "gender": "unknown"}
    score_unk, _ = score_pair(lost, found_unknown, ADJ)
    assert score_unk >= 0.6


def test_age_match_bands():
    # Child (<=12): full within 1 yr, 0 at 4 yrs
    assert age_match(6, 7) == 1.0
    assert 0.0 < age_match(6, 8) < 1.0
    assert age_match(6, 10) == pytest.approx(0.0)
    # Teen: full within 2 yrs
    assert age_match(15, 17) == 1.0
    assert age_match(15, 18) < 1.0
    # Adult: full within 5 yrs
    assert age_match(40, 45) == 1.0
    assert age_match(40, 47) < 1.0


@pytest.mark.asyncio
async def test_bidirectional_match_candidates_and_operator_route(monkeypatch):
    from app import ratelimit
    from app.models import MatchCandidate
    from sqlalchemy import select

    ratelimit.reset_all()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    zones_raw = json.loads(ZONES_GEOJSON.read_text(encoding="utf-8"))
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
        await db.commit()

    async def override_get_db():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Direction 1: Found submitted first, then Lost triggers MatchCandidate
            f1 = await client.post("/report", json={
                "type": "found",
                "reporter_chat_id": "tg-f1",
                "name": "Rohan",
                "age": 7,
                "gender": "male",
                "height_band": "child_small",
                "language_spoken": "Hindi",
                "distinguishing_marks": "birthmark on left cheek",
                "clothing_color": "maroon",
                "clothing_garment": "kurta-pajama",
                "zone_id": "har-ki-pauri",
            })
            assert f1.status_code == 200
            found1_id = f1.json()["report_id"]

            l1 = await client.post("/report", json={
                "type": "lost",
                "reporter_chat_id": "web-l1",
                "name": "Rohan",
                "age": 7,
                "gender": "male",
                "height_band": "child_small",
                "language_spoken": "Hindi",
                "distinguishing_marks": "left cheek birthmark",
                "clothing_color": "red",
                "clothing_garment": "kurta",
                "zone_id": "har-ki-pauri",
            })
            assert l1.status_code == 200
            lost1_id = l1.json()["report_id"]

            # Direction 2: Lost submitted first (Hindi), then Found triggers MatchCandidate
            l2 = await client.post("/report", json={
                "type": "lost",
                "reporter_chat_id": "web-l2",
                "age": 35,
                "gender": "female",
                "height_band": "adult",
                "clothing_color": "लाल",
                "clothing_garment": "साड़ी",
                "zone_id": "brahmakund",
            })
            assert l2.status_code == 200
            lost2_id = l2.json()["report_id"]

            f2 = await client.post("/report", json={
                "type": "found",
                "reporter_chat_id": "tg-f2",
                "age": 37,
                "gender": "female",
                "height_band": "adult",
                "clothing_color": "crimson",
                "clothing_garment": "sari",
                "zone_id": "brahmakund",
            })
            assert f2.status_code == 200
            found2_id = f2.json()["report_id"]

            # Operator-only GET /matches/candidates auth checks & route precedence
            monkeypatch.setattr(settings, "operator_api_key", "")
            assert (await client.get("/matches/candidates")).status_code == 503
            monkeypatch.setattr(settings, "operator_api_key", "op-secret")
            assert (await client.get("/matches/candidates")).status_code == 401

            cands_resp = await client.get(
                "/matches/candidates", headers={"X-Operator-Key": "op-secret"}
            )
            assert cands_resp.status_code == 200
            pairs = {(c["lost_id"], c["found_id"]): c for c in cands_resp.json()}
            assert (lost1_id, found1_id) in pairs
            assert (lost2_id, found2_id) in pairs
            assert pairs[(lost1_id, found1_id)]["status"] == "pending"
            assert pairs[(lost1_id, found1_id)]["score"] >= 0.6

            # Confirming updates candidate status to confirmed
            conf = await client.post(
                f"/matches/{found1_id}/confirm",
                json={"lost_report_id": lost1_id},
                headers={"X-Operator-Key": "op-secret"},
            )
            assert conf.status_code == 200

            async with session_maker() as db:
                row = (
                    await db.execute(
                        select(MatchCandidate).where(
                            MatchCandidate.lost_id == lost1_id,
                            MatchCandidate.found_id == found1_id,
                        )
                    )
                ).scalar_one()
                assert row.status == "confirmed"
    finally:
        ratelimit.reset_all()
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()
