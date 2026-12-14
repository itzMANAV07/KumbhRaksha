"""POST /report, GET /reports, GET /matches/candidates, GET /matches/{id}, POST /matches/{id}/confirm"""
from __future__ import annotations

import hashlib
import logging
import secrets
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_operator
from app.chat.intent import _VALID_ZONE_IDS
from app.clock import utc_now
from app.config import settings
from app.database import get_db
from app.matching import find_candidate_pairs, find_matches, score_pair
from app.models import LostReport, MatchCandidate, Zone, generate_claim_token
from app.ratelimit import limit_report_ip
from app.schemas import (
    ConfirmMatch,
    MatchCandidateResponse,
    MatchResult,
    OperatorReportResponse,
    ReportRequest,
    ReportResponse,
)

router = APIRouter(tags=["lost_found"])
logger = logging.getLogger(__name__)


def _hash_chat_ref(chat_id: str) -> str:
    return hashlib.sha256(chat_id.encode("utf-8")).hexdigest()[:8]


def _report_to_dict(r: LostReport) -> dict:
    return {
        "id": r.id,
        "type": r.type,
        "reporter_chat_id": r.reporter_chat_id,
        "name": r.name,
        "age": r.age,
        "gender": r.gender,
        "height_band": r.height_band,
        "language_spoken": r.language_spoken,
        "distinguishing_marks": r.distinguishing_marks,
        "clothing_color": r.clothing_color,
        "clothing_garment": r.clothing_garment,
        "zone_id": r.zone_id,
        "reported_at": r.reported_at,
        "status": r.status,
    }


async def _load_adjacency_map(db: AsyncSession) -> dict[str, list[str]]:
    zones_result = await db.execute(select(Zone))
    return {z.id: z.adjacency for z in zones_result.scalars().all()}


async def _populate_candidates_for_report(report: LostReport, db: AsyncSession) -> None:
    opposite_type = "found" if report.type == "lost" else "lost"
    opposite_rows = (
        await db.execute(
            select(LostReport).where(
                LostReport.type == opposite_type,
                LostReport.status == "open",
            )
        )
    ).scalars().all()
    if not opposite_rows:
        return

    adjacency_map = await _load_adjacency_map(db)
    pairs = find_candidate_pairs(
        _report_to_dict(report),
        [_report_to_dict(other) for other in opposite_rows],
        adjacency_map,
    )
    if not pairs:
        return

    for lost_id, found_id, score in pairs:
        existing = (
            await db.execute(
                select(MatchCandidate).where(
                    MatchCandidate.lost_id == lost_id,
                    MatchCandidate.found_id == found_id,
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            db.add(
                MatchCandidate(
                    lost_id=lost_id,
                    found_id=found_id,
                    score=score,
                    status="pending",
                    created_at=utc_now(),
                )
            )
        else:
            existing.score = score
    await db.commit()


@router.post("/report", response_model=ReportResponse, dependencies=[Depends(limit_report_ip)])
async def create_report(req: ReportRequest, db: AsyncSession = Depends(get_db)):
    if req.zone_id is not None:
        db_zone_ids = (await db.execute(select(Zone.id))).scalars().all()
        valid_ids = set(db_zone_ids) if db_zone_ids else _VALID_ZONE_IDS
        if req.zone_id not in valid_ids:
            raise HTTPException(status_code=422, detail=f"Unknown zone_id: {req.zone_id}")
    claim_token = generate_claim_token()
    report = LostReport(
        type=req.type,
        reporter_chat_id=req.reporter_chat_id,
        name=req.name,
        age=req.age,
        gender=req.gender,
        height_band=req.height_band,
        language_spoken=req.language_spoken,
        distinguishing_marks=req.distinguishing_marks,
        clothing_color=req.clothing_color,
        clothing_garment=req.clothing_garment,
        zone_id=req.zone_id,
        contact_phone=req.contact_phone if req.type == "lost" else None,
        claim_token=claim_token,
        reported_at=utc_now(),
        status="open",
    )
    db.add(report)
    await db.commit()
    await db.refresh(report)

    await _populate_candidates_for_report(report, db)

    # Notifications contain no personal descriptors and go only to Telegram
    # users who explicitly confirmed lost-and-found alert consent.
    try:
        from app.adapters.telegram import notify_lost_found_subscribers
        await notify_lost_found_subscribers(db, report.type)
    except Exception:
        logger.exception("Could not send lost-and-found notifications")

    return ReportResponse(report_id=report.id, claim_token=claim_token)


@router.get("/reports", response_model=list[OperatorReportResponse])
async def list_reports_operator(
    db: AsyncSession = Depends(get_db),
    _: None = Depends(require_operator),
):
    result = await db.execute(select(LostReport).order_by(LostReport.reported_at.desc()))
    return [
        OperatorReportResponse(
            id=r.id,
            type=r.type,
            chat_ref=_hash_chat_ref(r.reporter_chat_id),
            name=r.name,
            age=r.age,
            gender=r.gender,
            height_band=r.height_band,
            language_spoken=r.language_spoken,
            distinguishing_marks=r.distinguishing_marks,
            clothing_color=r.clothing_color,
            clothing_garment=r.clothing_garment,
            zone_id=r.zone_id,
            contact_phone=r.contact_phone,
            reported_at=r.reported_at,
            status=r.status,
        )
        for r in result.scalars().all()
    ]


@router.get("/matches/candidates", response_model=list[MatchCandidateResponse])
async def list_match_candidates(
    status: Optional[Literal["pending", "confirmed", "rejected"]] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(require_operator),
):
    stmt = select(MatchCandidate)
    if status is not None:
        stmt = stmt.where(MatchCandidate.status == status)
    stmt = stmt.order_by(MatchCandidate.score.desc(), MatchCandidate.id.desc())
    candidates = (await db.execute(stmt)).scalars().all()
    if not candidates:
        return []

    report_ids = {c.lost_id for c in candidates} | {c.found_id for c in candidates}
    reports = (
        await db.execute(select(LostReport).where(LostReport.id.in_(report_ids)))
    ).scalars().all()
    by_id = {r.id: r for r in reports}

    return [
        MatchCandidateResponse(
            id=c.id,
            lost_id=c.lost_id,
            found_id=c.found_id,
            score=c.score,
            status=c.status,
            created_at=c.created_at,
            lost_name=by_id[c.lost_id].name if c.lost_id in by_id else None,
            found_name=by_id[c.found_id].name if c.found_id in by_id else None,
            lost_zone_id=by_id[c.lost_id].zone_id if c.lost_id in by_id else None,
            found_zone_id=by_id[c.found_id].zone_id if c.found_id in by_id else None,
        )
        for c in candidates
    ]


@router.get("/matches/{report_id}", response_model=list[MatchResult])
async def get_matches(
    report_id: int,
    db: AsyncSession = Depends(get_db),
    x_claim_token: Optional[str] = Header(default=None, alias="X-Claim-Token"),
    x_operator_key: Optional[str] = Header(default=None, alias="X-Operator-Key"),
):
    is_operator = bool(
        settings.operator_api_key
        and x_operator_key is not None
        and secrets.compare_digest(x_operator_key, settings.operator_api_key)
    )

    if not is_operator:
        if not x_claim_token:
            raise HTTPException(
                status_code=401,
                detail="X-Claim-Token or X-Operator-Key header is required",
            )

    result = await db.execute(select(LostReport).where(LostReport.id == report_id))
    lost = result.scalar_one_or_none()

    if not is_operator:
        if (
            lost is None
            or lost.type != "lost"
            or not secrets.compare_digest(x_claim_token or "", lost.claim_token)
        ):
            raise HTTPException(status_code=403, detail="Invalid claim token")
    elif lost is None or lost.type != "lost":
        raise HTTPException(status_code=404, detail="Lost report not found")

    found_result = await db.execute(
        select(LostReport).where(LostReport.type == "found", LostReport.status == "open")
    )
    found_reports = [_report_to_dict(r) for r in found_result.scalars().all()]

    adjacency_map = await _load_adjacency_map(db)
    return find_matches(_report_to_dict(lost), found_reports, adjacency_map)


@router.post("/matches/{found_report_id}/confirm")
async def confirm_match(
    found_report_id: int,
    body: ConfirmMatch,
    db: AsyncSession = Depends(get_db),
    _: None = Depends(require_operator),
):
    found_res = await db.execute(select(LostReport).where(LostReport.id == found_report_id))
    found_report = found_res.scalar_one_or_none()
    if found_report is None:
        raise HTTPException(status_code=404, detail="Found report not found")
    if found_report.type != "found":
        raise HTTPException(status_code=400, detail=f"Report {found_report_id} is not a found report")

    lost_res = await db.execute(select(LostReport).where(LostReport.id == body.lost_report_id))
    lost_report = lost_res.scalar_one_or_none()
    if lost_report is None:
        raise HTTPException(status_code=404, detail="Lost report not found")
    if lost_report.type != "lost":
        raise HTTPException(status_code=400, detail=f"Report {body.lost_report_id} is not a lost report")

    if found_report.status != "open" or lost_report.status != "open":
        raise HTTPException(status_code=409, detail="Both reports must be open to confirm a match")

    found_report.status = "resolved"
    lost_report.status = "resolved"

    related_candidates = (
        await db.execute(
            select(MatchCandidate).where(
                or_(
                    MatchCandidate.lost_id == body.lost_report_id,
                    MatchCandidate.found_id == found_report_id,
                )
            )
        )
    ).scalars().all()

    exact_found = False
    for cand in related_candidates:
        if cand.lost_id == body.lost_report_id and cand.found_id == found_report_id:
            cand.status = "confirmed"
            exact_found = True
        elif cand.status == "pending":
            cand.status = "rejected"

    if not exact_found:
        adjacency_map = await _load_adjacency_map(db)
        score, _ = score_pair(
            _report_to_dict(lost_report),
            _report_to_dict(found_report),
            adjacency_map,
        )
        db.add(
            MatchCandidate(
                lost_id=body.lost_report_id,
                found_id=found_report_id,
                score=score,
                status="confirmed",
                created_at=utc_now(),
            )
        )

    await db.commit()
    return {
        "ok": True,
        "found_report_id": found_report_id,
        "lost_report_id": body.lost_report_id,
        "note": body.note,
    }
