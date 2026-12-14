"""
Risk engine: density -> level (with hysteresis) -> rolling forecast -> divert suggestion.
Implements AGENTS.md Sections 7.2, 7.3, 7.4 and Task 11 physics hardening.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional, Sequence

from app.clock import utc_now
from app.config import settings

HYSTERESIS_MARGIN = 0.2
LEVEL_ORDER: dict[str, int] = {"green": 0, "yellow": 1, "orange": 2, "red": 3}


@dataclass
class ZoneState:
    zone_id: str
    count: int = 0
    count_prev: int = 0
    area_m2: float = 1.0
    adjacency: list[str] = field(default_factory=list)
    density: float = 0.0
    level: str = "green"
    forecast_minutes: Optional[float] = None
    divert_to: Optional[str] = None
    updated_at: datetime = field(default_factory=utc_now)
    rate_history: deque[float] = field(default_factory=lambda: deque(maxlen=5))
    drop_streak: int = 0
    data_source: Literal["sim", "live"] = "sim"
    live_updated_at: Optional[datetime] = None


def compute_density(count: int, area_m2: float) -> float:
    """Return people per square metre."""
    if area_m2 <= 0:
        raise ValueError(f"area_m2 must be positive, got {area_m2}")
    return count / area_m2


def compute_level(density: float) -> str:
    """Map density to risk level per AGENTS.md Section 7.2."""
    if density >= settings.density_red:
        return "red"
    if density >= settings.density_orange:
        return "orange"
    if density >= settings.density_yellow:
        return "yellow"
    return "green"


def _level_threshold(level: str) -> float:
    if level == "red":
        return settings.density_red
    if level == "orange":
        return settings.density_orange
    if level == "yellow":
        return settings.density_yellow
    return 0.0


def apply_level_hysteresis(
    current_level: str,
    density: float,
    drop_streak: int,
) -> tuple[str, int]:
    """
    Escalate immediately when density crosses upward, but require density to stay
    below (current_threshold - 0.2) for 2 consecutive ticks before dropping a level.
    """
    raw_level = compute_level(density)
    if LEVEL_ORDER[raw_level] >= LEVEL_ORDER.get(current_level, 0):
        return raw_level, 0

    threshold = _level_threshold(current_level)
    if density < threshold - HYSTERESIS_MARGIN:
        new_streak = drop_streak + 1
        if new_streak >= 2:
            return raw_level, 0
        return current_level, new_streak
    return current_level, 0


def forecast_minutes(
    count_now: int,
    count_prev: int,
    area_m2: float,
    rate_history: Optional[Sequence[float] | deque[float]] = None,
    sim_minutes_per_tick: Optional[float] = None,
    tick_seconds: Optional[int] = None,
) -> Optional[float]:
    """
    Estimate simulated minutes until red threshold is reached using rolling rate_history.
    Returns None if already red, average net rate <= 0, or >= forecast window away.
    """
    dt_min = sim_minutes_per_tick if sim_minutes_per_tick is not None else settings.sim_minutes_per_tick
    if dt_min <= 0:
        raise ValueError(f"sim_minutes_per_tick must be positive, got {dt_min}")

    if rate_history:
        avg_rate_per_min = sum(rate_history) / len(rate_history)
    else:
        avg_rate_per_min = (count_now - count_prev) / dt_min

    if avg_rate_per_min <= 0:
        return None
    red_count = settings.density_red * area_m2
    if count_now >= red_count:
        return None  # already red
    minutes = (red_count - count_now) / avg_rate_per_min
    if minutes >= settings.forecast_window_minutes:
        return None
    return round(minutes, 1)


def suggest_divert(
    zone_id: str,
    zone_states: dict[str, ZoneState],
) -> Optional[str]:
    """
    Return the id of the safest adjacent zone (lowest density, not red).
    Returns None unless the source zone is orange/red or has forecast_minutes
    set, or if no safe adjacent zone exists.
    Implements AGENTS.md Section 7.4.
    """
    state = zone_states.get(zone_id)
    if state is None:
        return None
    if state.level not in ("orange", "red") and state.forecast_minutes is None:
        return None
    candidates = [
        zone_states[adj_id]
        for adj_id in state.adjacency
        if adj_id in zone_states and zone_states[adj_id].level != "red"
    ]
    if not candidates:
        return None
    best = min(candidates, key=lambda z: z.density)
    return best.zone_id


def update_state(state: ZoneState, record_rate: bool = True) -> ZoneState:
    """Recompute density, level (with hysteresis), rolling rate_history, and forecast."""
    state.density = compute_density(state.count, state.area_m2)
    state.level, state.drop_streak = apply_level_hysteresis(
        state.level, state.density, state.drop_streak
    )
    if record_rate:
        net_rate = (state.count - state.count_prev) / settings.sim_minutes_per_tick
        state.rate_history.append(net_rate)
    state.forecast_minutes = forecast_minutes(
        state.count,
        state.count_prev,
        state.area_m2,
        rate_history=state.rate_history,
        sim_minutes_per_tick=settings.sim_minutes_per_tick,
    )
    state.updated_at = utc_now()
    return state
