"""
Pydantic v2 schemas for request/response validation.
"""
from __future__ import annotations
from datetime import datetime
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, field_validator

CHAT_ID_PATTERN = r"^[A-Za-z0-9_:-]{1,64}$"


# ── Zone ────────────────────────────────────────────────────────────────────

class ZoneFeatureProperties(BaseModel):
    id: str
    name: str
    area_m2: float = Field(gt=0)
    capacity_assumed: int = Field(gt=0)
    adjacency: list[str] = Field(default_factory=list)

    @field_validator("area_m2")
    @classmethod
    def area_must_be_positive(cls, v):
        if v <= 0:
            raise ValueError("area_m2 must be positive")
        return v


class ZoneFeature(BaseModel):
    type: str
    properties: ZoneFeatureProperties
    geometry: dict[str, Any]


class ZoneGeoJSON(BaseModel):
    type: str
    features: list[ZoneFeature]


class ZoneResponse(BaseModel):
    id: str
    name: str
    area_m2: float
    capacity_assumed: int
    adjacency: list[str]
    geometry: dict[str, Any]
    # Runtime state (may be None if simulator not started)
    count: Optional[int] = None
    density: Optional[float] = None
    level: Optional[str] = None
    forecast_minutes: Optional[float] = None
    divert_to: Optional[str] = None
    data_source: Optional[Literal["sim", "live"]] = None


# ── Facility ─────────────────────────────────────────────────────────────────

class FacilitySchema(BaseModel):
    id: str
    name: str
    type: str
    lat: float = Field(..., ge=-90, le=90)
    lon: float = Field(..., ge=-180, le=180)
    zone_id: Optional[str] = None
    demo: bool = True


class FacilitiesList(BaseModel):
    facilities: list[FacilitySchema]

    @field_validator("facilities")
    @classmethod
    def must_not_be_empty(cls, v):
        if not v:
            raise ValueError("facilities list must not be empty")
        return v


# ── Chat ─────────────────────────────────────────────────────────────────────

class ChatRequest(BaseModel):
    chat_id: str = Field(..., pattern=CHAT_ID_PATTERN)
    text: str = Field(..., max_length=500)
    language: Optional[Literal["en", "hi", "bn", "mr", "gu", "te", "ta"]] = None
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lon: Optional[float] = Field(None, ge=-180, le=180)


class ChatResponse(BaseModel):
    text: str
    buttons: Optional[list[str]] = None


# ── SOS ──────────────────────────────────────────────────────────────────────

class SOSRequest(BaseModel):
    chat_id: str = Field(..., pattern=CHAT_ID_PATTERN)
    lat: float = Field(..., ge=-90, le=90)
    lon: float = Field(..., ge=-180, le=180)


class SOSResponse(BaseModel):
    incident_id: Optional[int] = None
    reply: str


# ── Lost & Found ─────────────────────────────────────────────────────────────

GenderType = Literal["male", "female", "other", "unknown"]
HeightBandType = Literal["child_small", "child", "teen", "adult"]


class ReportRequest(BaseModel):
    type: Literal["lost", "found"]
    reporter_chat_id: str = Field(..., pattern=CHAT_ID_PATTERN)
    name: Optional[str] = Field(None, max_length=60)
    age: Optional[int] = Field(None, ge=0, le=120)
    gender: Optional[GenderType] = None
    height_band: Optional[HeightBandType] = None
    language_spoken: Optional[str] = Field(None, max_length=60)
    distinguishing_marks: Optional[str] = Field(None, max_length=120)
    clothing_color: Optional[str] = Field(None, max_length=60)
    clothing_garment: Optional[str] = Field(None, max_length=60)
    zone_id: Optional[str] = None
    contact_phone: Optional[str] = Field(None, max_length=32)


class ReportResponse(BaseModel):
    report_id: int
    claim_token: str


class ConfirmMatch(BaseModel):
    lost_report_id: int
    note: Optional[str] = None


class OperatorReportResponse(BaseModel):
    id: int
    type: str
    chat_ref: str
    name: Optional[str] = None
    age: Optional[int] = None
    gender: Optional[str] = None
    height_band: Optional[str] = None
    language_spoken: Optional[str] = None
    distinguishing_marks: Optional[str] = None
    clothing_color: Optional[str] = None
    clothing_garment: Optional[str] = None
    zone_id: Optional[str] = None
    contact_phone: Optional[str] = None
    reported_at: datetime
    status: str


class MatchResult(BaseModel):
    found_report_id: int
    score: float
    score_breakdown: dict[str, float]
    name: Optional[str]
    age: Optional[int]
    gender: Optional[str] = None
    height_band: Optional[str] = None
    language_spoken: Optional[str] = None
    distinguishing_marks: Optional[str] = None
    clothing_color: Optional[str]
    clothing_garment: Optional[str]
    zone_id: Optional[str]
    reported_at: datetime


class MatchCandidateResponse(BaseModel):
    id: int
    lost_id: int
    found_id: int
    score: float
    status: Literal["pending", "confirmed", "rejected"]
    created_at: datetime
    lost_name: Optional[str] = None
    found_name: Optional[str] = None
    lost_zone_id: Optional[str] = None
    found_zone_id: Optional[str] = None


# ── Incidents ────────────────────────────────────────────────────────────────

class IncidentResponse(BaseModel):
    id: int
    chat_ref: str
    lat: Optional[float]
    lon: Optional[float]
    nearest_facility_id: Optional[str]
    status: str
    created_at: datetime


class IncidentStatusUpdate(BaseModel):
    status: Literal["acknowledged", "resolved", "cancelled"]


class IncidentZoneSummary(BaseModel):
    zone_id: Optional[str] = None
    open: int = 0
    acknowledged: int = 0
    resolved: int = 0
    cancelled: int = 0
    total: int = 0


class IncidentSummaryResponse(BaseModel):
    zones: list[IncidentZoneSummary]
    by_status: dict[str, int]
    total: int


# ── Sim control ──────────────────────────────────────────────────────────────

class ScenarioRequest(BaseModel):
    scenario: str


# ── Live Telemetry ───────────────────────────────────────────────────────────

class TelemetryReading(BaseModel):
    zone_id: str
    count: int = Field(..., ge=0)
    source: Literal["gate", "camera", "manual"]
    ts: Optional[datetime] = None


# ── LLM intent (Gemini response) ─────────────────────────────────────────────

class LLMIntentResponse(BaseModel):
    intent: str
    zone_id: Optional[str] = None
    language: Optional[str] = None
