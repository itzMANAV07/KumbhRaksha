"""
Proactive zone-level alerts for opted-in Telegram/web subscribers.
Implements AGENTS.md Section 10 and Section 12 Rule 6.
"""
from __future__ import annotations

import json
import logging
import pathlib
from datetime import timedelta
from typing import Any, Awaitable, Callable, Optional

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import telegram as tg_adapter
from app.chat import templates
from app.clock import utc_now
from app.config import settings
from app.models import Subscription, Zone

logger = logging.getLogger(__name__)

LEVEL_RANK: dict[str, int] = {"green": 0, "yellow": 1, "orange": 2, "red": 3}
_ZONES_GEOJSON_PATH = pathlib.Path(__file__).resolve().parents[2] / "data" / "zones.geojson"


def _load_fallback_zone_names() -> dict[str, str]:
    if not _ZONES_GEOJSON_PATH.exists():
        return {}
    raw = json.loads(_ZONES_GEOJSON_PATH.read_text(encoding="utf-8"))
    return {
        f["properties"]["id"]: f["properties"]["name"]
        for f in raw.get("features", [])
        if isinstance(f, dict) and isinstance(f.get("properties"), dict)
    }


def _extract_forecast_info(
    zone_id: str,
    forecasts: Optional[dict[str, Any]],
    states: dict[str, Any],
) -> tuple[Optional[float], Optional[str]]:
    forecast_val: Optional[float] = None
    divert_id: Optional[str] = None

    if forecasts and zone_id in forecasts:
        entry = forecasts[zone_id]
        if isinstance(entry, (int, float)):
            forecast_val = float(entry)
        elif isinstance(entry, dict):
            raw_fc = entry.get("forecast_minutes")
            if raw_fc is not None:
                forecast_val = float(raw_fc)
            divert_id = entry.get("divert_to")
        elif hasattr(entry, "forecast_minutes"):
            raw_fc = getattr(entry, "forecast_minutes", None)
            if raw_fc is not None:
                forecast_val = float(raw_fc)
            divert_id = getattr(entry, "divert_to", None)

    if divert_id is None and zone_id in states:
        divert_id = getattr(states[zone_id], "divert_to", None)

    return forecast_val, divert_id


async def _run_alerts(
    old_levels: dict[str, str],
    new_levels: dict[str, str],
    forecasts: Optional[dict[str, Any]],
    db: AsyncSession,
    sender: Callable[[str, str], Awaitable[Any]],
    states: dict[str, Any],
) -> int:
    triggered: list[tuple[str, str, Optional[float], Optional[str]]] = []
    for zone_id, new_lvl in new_levels.items():
        old_lvl = old_levels.get(zone_id, "green")
        rose_to_high = (
            new_lvl in ("orange", "red")
            and LEVEL_RANK.get(new_lvl, 0) > LEVEL_RANK.get(old_lvl, 0)
        )
        fc_min, divert_id = _extract_forecast_info(zone_id, forecasts, states)
        urgent_forecast = fc_min is not None and fc_min < 10.0
        if rose_to_high or urgent_forecast:
            triggered.append((zone_id, new_lvl, fc_min, divert_id))

    if not triggered:
        return 0

    zone_names = _load_fallback_zone_names()
    db_zones = (await db.execute(select(Zone))).scalars().all()
    for z in db_zones:
        zone_names[z.id] = z.name

    now = utc_now()
    cutoff = now - timedelta(minutes=settings.alert_cooldown_minutes)
    sent_count = 0

    for zone_id, level, fc_min, divert_id in triggered:
        subs = (
            await db.execute(
                select(Subscription).where(
                    Subscription.zone_id == zone_id,
                    or_(
                        Subscription.last_alerted_at.is_(None),
                        Subscription.last_alerted_at < cutoff,
                    ),
                )
            )
        ).scalars().all()
        if not subs:
            continue

        zone_name = zone_names.get(zone_id, zone_id)
        divert_name = zone_names.get(divert_id, divert_id) if divert_id else None

        for sub in subs:
            if sub.language == "hi":
                msg = templates.subscription_alert_hi(zone_name, level, divert_name, fc_min)
            else:
                msg = templates.subscription_alert_en(zone_name, level, divert_name, fc_min)
            delivered = await sender(sub.chat_id, msg)
            if delivered is not False:
                sub.last_alerted_at = now
                sent_count += 1

    if sent_count:
        await db.commit()
    return sent_count


async def process_level_changes(
    old_levels: dict[str, str],
    new_levels: dict[str, str],
    forecasts: Optional[dict[str, Any]] = None,
    *,
    db: Optional[AsyncSession] = None,
    sender: Optional[Callable[[str, str], Awaitable[Any]]] = None,
    zone_states: Optional[dict[str, Any]] = None,
) -> int:
    """
    Notify opted-in subscribers when a zone rises to orange/red or gets forecast_minutes < 10,
    respecting ALERT_COOLDOWN_MINUTES and updating last_alerted_at.
    """
    active_sender = sender or tg_adapter.send_text
    if zone_states is None:
        from app.sim import engine as sim_engine
        states = sim_engine.zone_state
    else:
        states = zone_states

    if db is not None:
        return await _run_alerts(old_levels, new_levels, forecasts, db, active_sender, states)

    from app.database import AsyncSessionLocal
    async with AsyncSessionLocal() as session:
        return await _run_alerts(old_levels, new_levels, forecasts, session, active_sender, states)
