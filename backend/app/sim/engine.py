"""
Simulator engine.
Runs as an asyncio background task. Manages zone_state dict and broadcasts
SSE events after each tick.
Implements AGENTS.md Section 7.1 and Task 11 physically bounded dynamics.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections import deque
from datetime import datetime, timezone
from typing import AsyncIterator, Optional

from app.clock import utc_now
from app.config import settings
from app.risk import ZoneState, compute_density, compute_level, suggest_divert, update_state
from app.sim.scenarios import DEFAULT_SCENARIO, SCENARIOS

logger = logging.getLogger(__name__)

# ── Shared state ──────────────────────────────────────────────────────────────

zone_state: dict[str, ZoneState] = {}
_active_scenario: str = DEFAULT_SCENARIO
_tick_num: int = 0

# SSE subscriber queues
_subscribers: list[asyncio.Queue] = []

# Seed counts per zone (reset target)
_seed_counts: dict[str, int] = {}

DIVERT_INFLOW_SHARE = 0.30
LIVE_TELEMETRY_TTL_SECONDS = 60.0


def _to_utc_naive(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _is_live_active(state: ZoneState, now: Optional[datetime] = None) -> bool:
    if state.live_updated_at is None:
        return False
    ref_now = now or utc_now()
    age = (ref_now - _to_utc_naive(state.live_updated_at)).total_seconds()
    return age < LIVE_TELEMETRY_TTL_SECONDS


def _serialize_zone(state: ZoneState) -> dict:
    return {
        "zone_id": state.zone_id,
        "count": state.count,
        "density": round(state.density, 4),
        "level": state.level,
        "forecast_minutes": state.forecast_minutes,
        "divert_to": state.divert_to,
        "data_source": state.data_source,
        "updated_at": state.updated_at.isoformat(),
    }


# ── Initialise ────────────────────────────────────────────────────────────────

def _reset_zone_to_seed(state: ZoneState, seed: int) -> None:
    """Reset a ZoneState cleanly back to its seeded baseline without polluting rate_history."""
    state.count = seed
    state.count_prev = seed
    state.rate_history.clear()
    state.drop_streak = 0
    state.level = compute_level(compute_density(seed, state.area_m2))
    state.divert_to = None
    state.data_source = "sim"
    state.live_updated_at = None
    update_state(state, record_rate=False)


def init_from_zones(zones: list[dict]) -> None:
    """
    Populate zone_state from a list of zone dicts loaded from the DB.
    Called from the FastAPI lifespan after DB seed.
    """
    global zone_state, _seed_counts
    for z in zones:
        seed = max(1, int(z["area_m2"] * 0.1))  # 0.1 p/m2 baseline
        state = ZoneState(
            zone_id=z["id"],
            count=seed,
            count_prev=seed,
            area_m2=z["area_m2"],
            adjacency=z.get("adjacency", []),
        )
        _reset_zone_to_seed(state, seed)
        zone_state[z["id"]] = state
        _seed_counts[z["id"]] = seed
    logger.info(f"Simulator initialised with {len(zone_state)} zones")


# ── Scenario control ──────────────────────────────────────────────────────────

async def set_scenario(name: str) -> None:
    global _active_scenario, _tick_num
    if name not in SCENARIOS:
        raise ValueError(f"Unknown scenario: {name}. Available: {list(SCENARIOS)}")
    _active_scenario = name
    _tick_num = 0
    # Every selected scenario starts from the same seeded baseline so runs repeat cleanly.
    for zone_id, state in zone_state.items():
        _reset_zone_to_seed(state, _seed_counts.get(zone_id, 0))
    # Apply and broadcast the first scenario step immediately on selection.
    await tick()
    logger.info(f"Scenario set to: {name}")


async def reset() -> None:
    global _active_scenario, _tick_num
    _active_scenario = DEFAULT_SCENARIO
    _tick_num = 0
    for zone_id, state in zone_state.items():
        _reset_zone_to_seed(state, _seed_counts.get(zone_id, 0))
    await _broadcast({"type": "reset"})
    logger.info("Simulator reset")


# ── Tick helpers ──────────────────────────────────────────────────────────────

def _spill_overflow(
    counts: dict[str, int],
    max_caps: dict[str, int],
    states: dict[str, ZoneState],
) -> int:
    """
    Cap every zone at max_density * area_m2 and spill excess people to adjacent zones
    with spare capacity (BFS along adjacency edges). Returns any unabsorbed overflow
    when the entire reachable graph is saturated at max_density.
    """
    unabsorbed = 0
    over_zones = sorted(
        (zid for zid, c in counts.items() if c > max_caps[zid]),
        key=lambda z: counts[z] - max_caps[z],
        reverse=True,
    )
    for zid in over_zones:
        overflow = counts[zid] - max_caps[zid]
        if overflow <= 0:
            continue
        counts[zid] = max_caps[zid]

        visited = {zid}
        queue: deque[str] = deque([zid])
        while queue and overflow > 0:
            curr = queue.popleft()
            adj_sorted = sorted(
                (a for a in states[curr].adjacency if a in counts and a not in visited),
                key=lambda a: counts[a] / max(states[a].area_m2, 1.0),
            )
            for adj_id in adj_sorted:
                visited.add(adj_id)
                queue.append(adj_id)
                spare = max(0, max_caps[adj_id] - counts[adj_id])
                if spare > 0 and overflow > 0:
                    transfer = min(overflow, spare)
                    counts[adj_id] += transfer
                    overflow -= transfer
                    if overflow == 0:
                        break
        unabsorbed += overflow
    return unabsorbed


# ── Live telemetry override ───────────────────────────────────────────────────

async def apply_live_reading(
    zone_id: str,
    count: int,
    ts: Optional[datetime] = None,
) -> ZoneState:
    """Override a zone's simulated count with a live reading while it is under 60 s old."""
    state = zone_state.get(zone_id)
    if state is None:
        raise KeyError(f"Unknown zone_id in simulator: {zone_id}")

    now = utc_now()
    reading_ts = _to_utc_naive(ts) if ts is not None else now
    if (now - reading_ts).total_seconds() >= LIVE_TELEMETRY_TTL_SECONDS:
        state.data_source = "sim"
        state.live_updated_at = None
        return state

    state.count_prev = state.count
    state.count = max(0, int(count))
    state.data_source = "live"
    state.live_updated_at = reading_ts
    update_state(state)

    for zid, s in zone_state.items():
        s.divert_to = suggest_divert(zid, zone_state)

    await _broadcast({
        "type": "tick",
        "tick_num": _tick_num,
        "scenario": _active_scenario,
        "zones": [_serialize_zone(s) for s in zone_state.values()],
    })
    return state


# ── Tick ──────────────────────────────────────────────────────────────────────

async def tick(enable_diversion: bool = True) -> dict:
    global _tick_num
    _tick_num += 1
    now = utc_now()
    dt_min = settings.sim_minutes_per_tick
    sim_minute = _tick_num * dt_min
    scenario_profiles = SCENARIOS.get(_active_scenario, {})

    old_levels = {zid: s.level for zid, s in zone_state.items()}

    live_zones = {zid for zid, s in zone_state.items() if _is_live_active(s, now)}
    for zid, s in zone_state.items():
        if zid in live_zones:
            s.data_source = "live"
        else:
            s.data_source = "sim"
            s.live_updated_at = None

    sim_zones = {zid: s for zid, s in zone_state.items() if zid not in live_zones}

    # Compute inflow (redirecting 30% from orange/red sim zones) and outflow for sim zones only
    adjusted_inflow: dict[str, int] = {zid: 0 for zid in sim_zones}
    outflows: dict[str, int] = {}
    raw_total_inflow = 0
    total_outflow = 0

    for zone_id, state in sim_zones.items():
        inflow_fn = scenario_profiles.get(zone_id)
        raw_in = max(0, int(round(inflow_fn(sim_minute) * dt_min))) if inflow_fn is not None else 0
        out = min(
            state.count,
            max(0, int(round(state.count * settings.outflow_rate_per_min * dt_min))),
        )
        outflows[zone_id] = out
        raw_total_inflow += raw_in
        total_outflow += out

        if (
            enable_diversion
            and state.level in ("orange", "red")
            and state.divert_to
            and state.divert_to in sim_zones
        ):
            diverted = int(round(raw_in * DIVERT_INFLOW_SHARE))
            adjusted_inflow[zone_id] += raw_in - diverted
            adjusted_inflow[state.divert_to] += diverted
        else:
            adjusted_inflow[zone_id] += raw_in

    new_counts = {
        zone_id: max(0, state.count + adjusted_inflow[zone_id] - outflows[zone_id])
        for zone_id, state in sim_zones.items()
    }
    max_caps = {
        zone_id: int(settings.max_density * state.area_m2)
        for zone_id, state in sim_zones.items()
    }
    unabsorbed = _spill_overflow(new_counts, max_caps, sim_zones)

    # Pass 1: apply counts and recompute risk state for every zone
    for zone_id, state in zone_state.items():
        state.count_prev = state.count
        if zone_id in sim_zones:
            state.count = new_counts[zone_id]
        update_state(state)

    # Pass 2: compute divert_to from the fully updated zone states
    for zone_id, state in zone_state.items():
        state.divert_to = suggest_divert(zone_id, zone_state)

    new_levels = {zid: s.level for zid, s in zone_state.items()}

    # Build SSE payload
    zones_payload = [_serialize_zone(state) for state in zone_state.values()]

    event = {
        "type": "tick",
        "tick_num": _tick_num,
        "scenario": _active_scenario,
        "zones": zones_payload,
    }
    await _broadcast(event)

    return {
        "old_levels": old_levels,
        "new_levels": new_levels,
        "forecasts": {zid: s.forecast_minutes for zid, s in zone_state.items()},
        "inflow": raw_total_inflow - unabsorbed,
        "outflow": total_outflow,
    }


# ── Background task ───────────────────────────────────────────────────────────

async def run_forever() -> None:
    from app import alerts

    logger.info(f"Simulator starting (tick every {settings.sim_tick_seconds}s)")
    while True:
        await asyncio.sleep(settings.sim_tick_seconds)
        try:
            tick_result = await tick()
            try:
                await alerts.process_level_changes(
                    tick_result["old_levels"],
                    tick_result["new_levels"],
                    tick_result.get("forecasts", {}),
                )
            except Exception as alert_exc:
                logger.error(f"Alert processing error: {alert_exc}", exc_info=True)
        except Exception as exc:
            logger.error(f"Simulator tick error: {exc}", exc_info=True)


# ── SSE broadcast ─────────────────────────────────────────────────────────────

async def _broadcast(event: dict) -> None:
    data = json.dumps(event)
    dead = []
    for q in _subscribers:
        try:
            q.put_nowait(data)
        except asyncio.QueueFull:
            dead.append(q)
    for q in dead:
        _subscribers.remove(q)


async def subscribe() -> AsyncIterator[str]:
    """Yield SSE-formatted event strings for a new subscriber."""
    q: asyncio.Queue = asyncio.Queue(maxsize=100)
    _subscribers.append(q)
    try:
        zones_payload = [_serialize_zone(s) for s in zone_state.values()]
        initial = json.dumps({"type": "init", "scenario": _active_scenario, "zones": zones_payload})
        yield initial

        while True:
            data = await q.get()
            yield data
    finally:
        if q in _subscribers:
            _subscribers.remove(q)


async def broadcast_incident(incident_data: dict) -> None:
    """Broadcast a redacted SOS incident event to all SSE subscribers."""
    public_payload = {
        "id": incident_data.get("id"),
        "zone_id": incident_data.get("zone_id"),
        "status": incident_data.get("status"),
        "created_at": incident_data.get("created_at"),
    }
    await _broadcast({"type": "incident", "incident": public_payload})
