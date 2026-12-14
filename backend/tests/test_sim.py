"""Tests for the simulator engine (M2)."""
import asyncio
import json
import pathlib
import pytest
from app.risk import ZoneState
from app.sim import engine

ZONES_GEOJSON = pathlib.Path(__file__).resolve().parents[2] / "data" / "zones.geojson"


def setup_engine(zones: list[dict] | None = None):
    engine.zone_state.clear()
    engine._seed_counts.clear()
    engine._active_scenario = "idle"
    engine._tick_num = 0
    engine._subscribers.clear()
    if zones is None:
        zones = [
            {"id": "z1", "name": "Zone 1", "area_m2": 500.0,
             "capacity_assumed": 2000, "adjacency": ["z2"]},
            {"id": "z2", "name": "Zone 2", "area_m2": 300.0,
             "capacity_assumed": 1200, "adjacency": ["z1"]},
        ]
    engine.init_from_zones(zones)


def load_geojson_zones() -> list[dict]:
    raw = json.loads(ZONES_GEOJSON.read_text(encoding="utf-8"))
    return [feature["properties"] for feature in raw["features"]]


@pytest.mark.asyncio
async def test_tick_increases_count_with_scenario():
    setup_engine()
    from app.config import settings
    from app.sim.scenarios import SCENARIOS
    SCENARIOS["test_up"] = {
        "z1": lambda sim_min: 100.0,
    }
    try:
        await engine.set_scenario("test_up")
        before = engine.zone_state["z1"].count
        expected_outflow = min(before, int(round(before * settings.outflow_rate_per_min * settings.sim_minutes_per_tick)))
        await engine.tick()
        assert engine.zone_state["z1"].count == before + 100 - expected_outflow
    finally:
        SCENARIOS.pop("test_up", None)


@pytest.mark.asyncio
async def test_reset_restores_seed():
    setup_engine()
    engine.zone_state["z1"].count = 99999
    await engine.reset()
    assert engine.zone_state["z1"].count == engine._seed_counts["z1"]
    assert len(engine.zone_state["z1"].rate_history) == 0


@pytest.mark.asyncio
async def test_tick_emits_event():
    setup_engine()
    q = asyncio.Queue()
    engine._subscribers.append(q)
    await engine.tick()
    assert not q.empty()
    import json
    event = json.loads(q.get_nowait())
    assert event["type"] == "tick"


@pytest.mark.asyncio
async def test_stampede_risk_divert_never_points_to_red():
    setup_engine(load_geojson_zones())
    await engine.set_scenario("stampede_risk")  # tick 1
    for _ in range(3):  # ticks 2, 3, 4
        await engine.tick()
    for state in engine.zone_state.values():
        if state.divert_to is not None:
            assert engine.zone_state[state.divert_to].level != "red", (
                f"{state.zone_id} divert_to={state.divert_to} is already red"
            )
    assert engine.zone_state["brahmakund"].divert_to is None


@pytest.mark.asyncio
async def test_calm_scenario_divert_is_always_none():
    setup_engine(load_geojson_zones())
    await engine.set_scenario("calm")
    for _ in range(4):
        for state in engine.zone_state.values():
            assert state.divert_to is None
        await engine.tick()
    for state in engine.zone_state.values():
        assert state.divert_to is None


@pytest.mark.asyncio
async def test_density_never_exceeds_max_density():
    from app.config import settings
    setup_engine(load_geojson_zones())
    await engine.set_scenario("stampede_risk")
    for _ in range(25):
        await engine.tick()
        for state in engine.zone_state.values():
            assert state.density <= settings.max_density + 1e-9
            assert state.count <= int(settings.max_density * state.area_m2)


@pytest.mark.asyncio
async def test_people_conserved_apart_from_inflow_and_outflow():
    from app.sim.scenarios import SCENARIOS

    # 3-zone chain verifying overflow spills into adjacent zones without losing people
    zones = [
        {"id": "z1", "name": "Z1", "area_m2": 100.0, "capacity_assumed": 400, "adjacency": ["z2"]},
        {"id": "z2", "name": "Z2", "area_m2": 100.0, "capacity_assumed": 400, "adjacency": ["z1", "z3"]},
        {"id": "z3", "name": "Z3", "area_m2": 500.0, "capacity_assumed": 2000, "adjacency": ["z2"]},
    ]
    setup_engine(zones)
    SCENARIOS["test_spill"] = {"z1": lambda t: 500.0}
    try:
        await engine.set_scenario("test_spill")
        for _ in range(5):
            before = sum(s.count for s in engine.zone_state.values())
            info = await engine.tick()
            after = sum(s.count for s in engine.zone_state.values())
            assert after == before + info["inflow"] - info["outflow"]
        # Z1 capped at 600 (6.0 * 100) and overflow spilled to Z2/Z3
        assert engine.zone_state["z1"].count == 600
        assert engine.zone_state["z2"].count > engine._seed_counts["z2"]
    finally:
        SCENARIOS.pop("test_spill", None)

    # Full GeoJSON peak_snan_morning run conserves people on every tick
    setup_engine(load_geojson_zones())
    await engine.set_scenario("peak_snan_morning")
    for _ in range(20):
        before = sum(s.count for s in engine.zone_state.values())
        info = await engine.tick()
        after = sum(s.count for s in engine.zone_state.values())
        assert after == before + info["inflow"] - info["outflow"]


@pytest.mark.asyncio
async def test_same_scenario_twice_gives_identical_numbers():
    setup_engine(load_geojson_zones())
    await engine.set_scenario("peak_snan_morning")
    run1 = [{zid: s.count for zid, s in engine.zone_state.items()}]
    for _ in range(10):
        await engine.tick()
        run1.append({zid: s.count for zid, s in engine.zone_state.items()})

    # Run another scenario in between to verify no RNG drift across runs
    await engine.set_scenario("evening_aarti")
    for _ in range(5):
        await engine.tick()

    await engine.set_scenario("peak_snan_morning")
    run2 = [{zid: s.count for zid, s in engine.zone_state.items()}]
    for _ in range(10):
        await engine.tick()
        run2.append({zid: s.count for zid, s in engine.zone_state.items()})

    assert run1 == run2


@pytest.mark.asyncio
async def test_diversion_reduces_peak_density():
    setup_engine(load_geojson_zones())
    await engine.set_scenario("peak_snan_morning")
    peak_divert_on = engine.zone_state["har-ki-pauri"].density
    for _ in range(18):
        await engine.tick(enable_diversion=True)
        peak_divert_on = max(peak_divert_on, engine.zone_state["har-ki-pauri"].density)

    setup_engine(load_geojson_zones())
    engine._active_scenario = "peak_snan_morning"
    engine._tick_num = 0
    await engine.tick(enable_diversion=False)
    peak_divert_off = engine.zone_state["har-ki-pauri"].density
    for _ in range(18):
        await engine.tick(enable_diversion=False)
        peak_divert_off = max(peak_divert_off, engine.zone_state["har-ki-pauri"].density)

    assert peak_divert_on < peak_divert_off


@pytest.mark.asyncio
async def test_forecast_none_at_steady_state():
    from app.sim.scenarios import SCENARIOS

    setup_engine([{"id": "z1", "name": "Z1", "area_m2": 1000.0, "capacity_assumed": 4000, "adjacency": []}])
    # Initial seed = 100; steady outflow = round(100 * 0.03) = 3 people/min
    SCENARIOS["test_steady"] = {"z1": lambda t: 3.0}
    try:
        await engine.set_scenario("test_steady")
        for _ in range(6):
            await engine.tick()
        assert engine.zone_state["z1"].forecast_minutes is None
    finally:
        SCENARIOS.pop("test_steady", None)
