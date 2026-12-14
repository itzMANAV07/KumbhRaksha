"""POST /telemetry — Operator live crowd count ingestion."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_operator
from app.chat.intent import _VALID_ZONE_IDS
from app.database import get_db
from app.models import Zone
from app.risk import ZoneState
from app.schemas import TelemetryReading
from app.sim import engine as sim_engine

router = APIRouter(prefix="/telemetry", tags=["telemetry"])


@router.post("")
async def post_telemetry(
    req: TelemetryReading,
    db: AsyncSession = Depends(get_db),
    _: None = Depends(require_operator),
):
    db_zones = (await db.execute(select(Zone))).scalars().all()
    zone_by_id = {z.id: z for z in db_zones}
    valid_ids = set(zone_by_id) if zone_by_id else _VALID_ZONE_IDS
    if req.zone_id not in valid_ids:
        raise HTTPException(status_code=422, detail=f"Unknown zone_id: {req.zone_id}")

    if req.zone_id not in sim_engine.zone_state and req.zone_id in zone_by_id:
        z = zone_by_id[req.zone_id]
        sim_engine.zone_state[z.id] = ZoneState(
            zone_id=z.id,
            count=0,
            count_prev=0,
            area_m2=z.area_m2,
            adjacency=z.adjacency,
        )

    state = await sim_engine.apply_live_reading(req.zone_id, req.count, req.ts)
    return {
        "ok": True,
        "zone_id": req.zone_id,
        "count": state.count,
        "density": round(state.density, 4),
        "level": state.level,
        "data_source": state.data_source,
        "source": req.source,
    }
