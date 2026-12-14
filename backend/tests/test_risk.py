"""Tests for the risk engine (M2)."""
from collections import deque
import pytest
from app.risk import (
    compute_density,
    compute_level,
    forecast_minutes,
    suggest_divert,
    update_state,
    ZoneState,
)


def test_density_math():
    assert compute_density(1000, 500) == pytest.approx(2.0)
    assert compute_density(0, 100) == pytest.approx(0.0)

def test_density_zero_area_raises():
    with pytest.raises(ValueError):
        compute_density(100, 0)

def test_level_boundaries():
    assert compute_level(0.5) == "green"
    assert compute_level(1.0) == "yellow"
    assert compute_level(2.5) == "orange"
    assert compute_level(4.0) == "red"
    assert compute_level(5.0) == "red"

def test_forecast_positive_rate():
    history = deque([100.0, 100.0], maxlen=5)
    result = forecast_minutes(
        count_now=1000,
        count_prev=900,
        area_m2=500,
        rate_history=history,
        sim_minutes_per_tick=1.0,
    )
    # red_count = 4.0 * 500 = 2000; (2000 - 1000) / 100 = 10.0 sim-min
    assert result == pytest.approx(10.0)

def test_forecast_zero_and_negative_avg_rate():
    assert forecast_minutes(
        count_now=1000,
        count_prev=1000,
        area_m2=500,
        rate_history=deque([0.0], maxlen=5),
        sim_minutes_per_tick=1.0,
    ) is None
    assert forecast_minutes(
        count_now=1000,
        count_prev=1010,
        area_m2=500,
        rate_history=deque([50.0, -60.0], maxlen=5),
        sim_minutes_per_tick=1.0,
    ) is None

def test_forecast_uses_last_5_rate_history():
    state = ZoneState(zone_id="a", count=1000, count_prev=800, area_m2=500)
    update_state(state)
    update_state(state)
    assert state.forecast_minutes is not None
    # Replace last 5 ticks with zero net growth
    for _ in range(5):
        state.count_prev = state.count
        update_state(state)
    assert len(state.rate_history) == 5
    assert state.forecast_minutes is None

def test_level_hysteresis_requires_two_ticks_below_margin():
    state = ZoneState(zone_id="a", count=450, count_prev=450, area_m2=100)
    update_state(state)
    assert state.level == "red"

    # Inside hysteresis band (4.0 - 0.2 = 3.8): stays red indefinitely
    for _ in range(3):
        state.count_prev = state.count
        state.count = 390
        update_state(state)
        assert state.level == "red"

    # 1 tick below 3.8: still red
    state.count_prev = state.count
    state.count = 370
    update_state(state)
    assert state.level == "red"

    # Bounce back above 3.8: resets drop streak
    state.count_prev = state.count
    state.count = 385
    update_state(state)
    assert state.level == "red"

    # Needs 2 consecutive ticks below 3.8 to drop to orange
    state.count_prev = state.count
    state.count = 370
    update_state(state)
    assert state.level == "red"
    state.count_prev = state.count
    state.count = 370
    update_state(state)
    assert state.level == "orange"

    # Rising escalates immediately without delay
    state.count_prev = state.count
    state.count = 410
    update_state(state)
    assert state.level == "red"

def test_divert_selects_safest():
    states = {
        "a": ZoneState(zone_id="a", count=200, area_m2=100, adjacency=["b", "c"]),
        "b": ZoneState(zone_id="b", count=50, area_m2=100, adjacency=["a"]),
        "c": ZoneState(zone_id="c", count=300, area_m2=100, adjacency=["a"]),
    }
    for s in states.values():
        update_state(s)
    result = suggest_divert("a", states)
    assert result == "b"

def test_divert_no_safe_zone():
    states = {
        "a": ZoneState(zone_id="a", count=5000, area_m2=100, adjacency=["b"]),
        "b": ZoneState(zone_id="b", count=5000, area_m2=100, adjacency=["a"]),
    }
    for s in states.values():
        update_state(s)
    result = suggest_divert("a", states)
    assert result is None
