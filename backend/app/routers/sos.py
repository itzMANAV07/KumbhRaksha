"""POST /sos — SOS / incident endpoint."""
from __future__ import annotations
from datetime import timedelta
import json
import logging
import pathlib
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.auth import require_operator
from app.clock import utc_now
from app.database import get_db
from app.models import Incident, Facility, Zone
from app.privacy import anon
from app.ratelimit import limit_sos_by_chat_id
from app.schemas import (
    SOSRequest,
    SOSResponse,
    ChatResponse,
    IncidentResponse,
    IncidentStatusUpdate,
    IncidentSummaryResponse,
    IncidentZoneSummary,
    FacilitySchema,
)
from app.sos import EMERGENCY_FACILITY_TYPES, find_nearest_facility, haversine_km, build_sos_reply
from app.chat import templates
from app.sim import engine as sim_engine

router = APIRouter(tags=["sos"])
logger = logging.getLogger(__name__)

MAX_SOS_AREA_KM = 25.0
SOS_DEDUPE_WINDOW_MINUTES = 5
_ZONES_GEOJSON_PATH = pathlib.Path(__file__).resolve().parents[3] / "data" / "zones.geojson"


def _geometry_centroid(geometry: dict) -> Optional[tuple[float, float]]:
    """Return (lat, lon) centroid for a GeoJSON Polygon or MultiPolygon."""
    geom_type = geometry.get("type")
    coords = geometry.get("coordinates") or []
    points: list[list[float]] = []
    if geom_type == "Polygon" and coords:
        ring = coords[0]
        points = ring[:-1] if len(ring) > 1 and ring[0] == ring[-1] else ring
    elif geom_type == "MultiPolygon" and coords:
        for poly in coords:
            if poly and poly[0]:
                ring = poly[0]
                pts = ring[:-1] if len(ring) > 1 and ring[0] == ring[-1] else ring
                points.extend(pts)
    if not points:
        return None
    return (
        sum(float(p[1]) for p in points) / len(points),
        sum(float(p[0]) for p in points) / len(points),
    )


def _zone_centroids(zones: list[Zone]) -> list[tuple[float, float]]:
    """Collect centroids from DB zones, falling back to zones.geojson if DB is unseeded."""
    geoms: list[dict] = []
    if zones:
        for z in zones:
            try:
                geoms.append(z.geometry)
            except Exception:
                continue
    elif _ZONES_GEOJSON_PATH.exists():
        raw = json.loads(_ZONES_GEOJSON_PATH.read_text(encoding="utf-8"))
        for feat in raw.get("features", []):
            geom = feat.get("geometry")
            if isinstance(geom, dict):
                geoms.append(geom)

    centroids: list[tuple[float, float]] = []
    for geom in geoms:
        centroid = _geometry_centroid(geom)
        if centroid is not None:
            centroids.append(centroid)
    return centroids


async def cancel_latest_open_incident(chat_id: str, db: AsyncSession) -> bool:
    """Mark chat_id's latest open SOS incident as cancelled."""
    res = await db.execute(
        select(Incident)
        .where(Incident.chat_id == chat_id, Incident.status == "open")
        .order_by(Incident.created_at.desc(), Incident.id.desc())
        .limit(1)
    )
    incident = res.scalar_one_or_none()
    if incident is None:
        return False
    incident.status = "cancelled"
    await db.commit()
    logger.info(f"SOS incident {incident.id} cancelled")
    return True


def _point_in_ring(lon: float, lat: float, ring: list) -> bool:
    if len(ring) < 3:
        return False
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat):
            x_intersect = (xj - xi) * (lat - yi) / (yj - yi) + xi
            if lon < x_intersect:
                inside = not inside
        j = i
    return inside


def _point_in_geometry(lon: float, lat: float, geometry: dict) -> bool:
    geom_type = geometry.get("type")
    coords = geometry.get("coordinates") or []
    if geom_type == "Polygon":
        if not coords or not _point_in_ring(lon, lat, coords[0]):
            return False
        return not any(_point_in_ring(lon, lat, hole) for hole in coords[1:])
    if geom_type == "MultiPolygon":
        for poly in coords:
            if poly and _point_in_ring(lon, lat, poly[0]) and not any(
                _point_in_ring(lon, lat, hole) for hole in poly[1:]
            ):
                return True
    return False


def _resolve_incident_zone_id(
    lat: Optional[float],
    lon: Optional[float],
    nearest_facility_id: Optional[str],
    zones: list[Zone],
    facility_zone_map: dict[str, Optional[str]],
) -> Optional[str]:
    if lat is not None and lon is not None:
        for z in zones:
            try:
                if _point_in_geometry(lon, lat, z.geometry):
                    return z.id
            except Exception:
                continue
    if nearest_facility_id:
        return facility_zone_map.get(nearest_facility_id)
    return None


@router.get("/facilities", response_model=list[FacilitySchema])
async def list_facilities(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Facility).order_by(Facility.name))
    return [
        FacilitySchema(
            id=f.id, name=f.name, type=f.type, lat=f.lat, lon=f.lon,
            zone_id=f.zone_id, demo=f.demo,
        )
        for f in result.scalars().all()
    ]


async def _handle_sos(
    chat_id: str,
    lat: float,
    lon: float,
    language: str,
    lite_mode: bool,
    db: AsyncSession,
    return_incident: bool = False,
) -> ChatResponse | tuple[ChatResponse, Incident]:
    zones_result = await db.execute(select(Zone))
    zones = zones_result.scalars().all()
    centroids = _zone_centroids(zones)
    if centroids:
        nearest_zone_km = min(haversine_km(lat, lon, c_lat, c_lon) for c_lat, c_lon in centroids)
        if nearest_zone_km > MAX_SOS_AREA_KM:
            reply = build_sos_reply(None, lat, lon)
            if lite_mode:
                reply = templates.lite(reply)
            response = ChatResponse(text=reply)
            if return_incident:
                return response, Incident(
                    chat_id=chat_id,
                    lat=lat,
                    lon=lon,
                    nearest_facility_id=None,
                    status="rejected",
                )
            return response

    result = await db.execute(select(Facility))
    db_facilities = result.scalars().all()
    facilities = [
        {"id": f.id, "name": f.name, "type": f.type, "lat": f.lat, "lon": f.lon, "zone_id": f.zone_id}
        for f in db_facilities
    ]
    facility_zone_map = {f.id: f.zone_id for f in db_facilities}
    nearest = find_nearest_facility(
        lat, lon, facilities, types=EMERGENCY_FACILITY_TYPES
    )

    zone_id = _resolve_incident_zone_id(
        lat,
        lon,
        nearest["id"] if nearest else None,
        zones,
        facility_zone_map,
    )

    cutoff = utc_now() - timedelta(minutes=SOS_DEDUPE_WINDOW_MINUTES)
    existing_res = await db.execute(
        select(Incident)
        .where(
            Incident.chat_id == chat_id,
            Incident.status == "open",
            Incident.created_at >= cutoff,
        )
        .order_by(Incident.created_at.desc(), Incident.id.desc())
        .limit(1)
    )
    existing = existing_res.scalar_one_or_none()

    if existing is not None:
        existing.lat = lat
        existing.lon = lon
        existing.nearest_facility_id = nearest["id"] if nearest else None
        await db.commit()
        await db.refresh(existing)
        incident = existing
        logger.info(f"SOS incident {incident.id} updated")
    else:
        incident = Incident(
            chat_id=chat_id,
            lat=lat,
            lon=lon,
            nearest_facility_id=nearest["id"] if nearest else None,
            status="open",
            created_at=utc_now(),
        )
        db.add(incident)
        await db.commit()
        await db.refresh(incident)

        # Broadcast redacted public SSE payload (no chat_id, lat, lon)
        incident_data = {
            "id": incident.id,
            "zone_id": zone_id,
            "status": incident.status,
            "created_at": incident.created_at.isoformat(),
        }
        await sim_engine.broadcast_incident(incident_data)
        logger.info(f"SOS incident {incident.id} created")

    # Build reply
    if nearest:
        dist = haversine_km(lat, lon, nearest["lat"], nearest["lon"])
        maps_link = f"https://maps.google.com/?q={nearest['lat']},{nearest['lon']}"
        if language == "hi":
            reply = templates.sos_reply_hi(
                nearest["name"], dist, maps_link, facility_type=nearest.get("type")
            )
        else:
            reply = templates.sos_reply_en(
                nearest["name"], dist, maps_link, facility_type=nearest.get("type")
            )
    else:
        reply = build_sos_reply(None, lat, lon)

    if lite_mode:
        reply = templates.lite(reply)

    response = ChatResponse(text=reply)
    if return_incident:
        return response, incident
    return response


@router.post("/sos", response_model=SOSResponse, dependencies=[Depends(limit_sos_by_chat_id)])
async def sos(req: SOSRequest, db: AsyncSession = Depends(get_db)):
    response, incident = await _handle_sos(
        req.chat_id, req.lat, req.lon, "en", False, db, return_incident=True
    )
    return SOSResponse(incident_id=incident.id, reply=response.text)


@router.get("/incidents/summary", response_model=IncidentSummaryResponse)
async def incidents_summary(db: AsyncSession = Depends(get_db)):
    incidents_res = await db.execute(select(Incident))
    zones_res = await db.execute(select(Zone))
    fac_res = await db.execute(select(Facility))

    incidents = incidents_res.scalars().all()
    zones = zones_res.scalars().all()
    facility_zone_map = {f.id: f.zone_id for f in fac_res.scalars().all()}

    zone_buckets: dict[Optional[str], dict[str, int]] = {}
    by_status: dict[str, int] = {"open": 0, "acknowledged": 0, "resolved": 0, "cancelled": 0}

    for inc in incidents:
        zid = _resolve_incident_zone_id(
            inc.lat, inc.lon, inc.nearest_facility_id, zones, facility_zone_map
        )
        bucket = zone_buckets.setdefault(
            zid,
            {"open": 0, "acknowledged": 0, "resolved": 0, "cancelled": 0, "total": 0},
        )
        status = inc.status if inc.status in by_status else "open"
        bucket[status] += 1
        bucket["total"] += 1
        by_status[status] += 1

    zone_summaries = [
        IncidentZoneSummary(zone_id=zid, **counts)
        for zid, counts in sorted(
            zone_buckets.items(), key=lambda item: (item[0] is None, item[0] or "")
        )
    ]
    return IncidentSummaryResponse(
        zones=zone_summaries,
        by_status=by_status,
        total=len(incidents),
    )


@router.get("/incidents", response_model=list[IncidentResponse])
async def list_incidents(
    db: AsyncSession = Depends(get_db),
    _: None = Depends(require_operator),
):
    result = await db.execute(select(Incident).order_by(Incident.created_at.desc()))
    return [
        IncidentResponse(
            id=i.id,
            chat_ref=anon(i.chat_id),
            lat=i.lat,
            lon=i.lon,
            nearest_facility_id=i.nearest_facility_id,
            status=i.status,
            created_at=i.created_at,
        )
        for i in result.scalars().all()
    ]


@router.patch("/incidents/{incident_id}")
async def update_incident(
    incident_id: int,
    body: IncidentStatusUpdate,
    db: AsyncSession = Depends(get_db),
    _: None = Depends(require_operator),
):
    result = await db.execute(select(Incident).where(Incident.id == incident_id))
    incident = result.scalar_one_or_none()
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    incident.status = body.status
    await db.commit()
    return {"ok": True, "status": body.status}
