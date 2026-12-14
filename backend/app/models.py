"""
SQLAlchemy ORM models.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional
import json
import secrets
import string

from sqlalchemy import String, Float, Integer, Boolean, DateTime, Text, JSON, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.clock import utc_now
from app.database import Base


_CLAIM_ALPHABET = string.ascii_uppercase + string.digits


def generate_claim_token() -> str:
    return "".join(secrets.choice(_CLAIM_ALPHABET) for _ in range(10))


class Zone(Base):
    __tablename__ = "zones"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    area_m2: Mapped[float] = mapped_column(Float, nullable=False)
    capacity_assumed: Mapped[int] = mapped_column(Integer, nullable=False)
    # Store adjacency as JSON list
    adjacency_json: Mapped[str] = mapped_column(Text, default="[]")
    # Store GeoJSON geometry as text
    geometry_json: Mapped[str] = mapped_column(Text, nullable=False)

    @property
    def adjacency(self):
        return json.loads(self.adjacency_json)

    @adjacency.setter
    def adjacency(self, value):
        self.adjacency_json = json.dumps(value)

    @property
    def geometry(self):
        return json.loads(self.geometry_json)

    @geometry.setter
    def geometry(self, value):
        self.geometry_json = json.dumps(value)


class Facility(Base):
    __tablename__ = "facilities"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    type: Mapped[str] = mapped_column(String, nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    zone_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    demo: Mapped[bool] = mapped_column(Boolean, default=True)


class LostReport(Base):
    __tablename__ = "lost_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    type: Mapped[str] = mapped_column(String, nullable=False)  # lost | found
    reporter_chat_id: Mapped[str] = mapped_column(String, nullable=False)
    name: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    age: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    gender: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    height_band: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    language_spoken: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    distinguishing_marks: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    clothing_color: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    clothing_garment: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    zone_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    contact_phone: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    claim_token: Mapped[str] = mapped_column(String, nullable=False, default=generate_claim_token)
    reported_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    status: Mapped[str] = mapped_column(String, default="open")  # open | resolved


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chat_id: Mapped[str] = mapped_column(String, nullable=False)
    lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    lon: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    nearest_facility_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class Subscription(Base):
    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chat_id: Mapped[str] = mapped_column(String, nullable=False)
    zone_id: Mapped[str] = mapped_column(String, nullable=False)
    language: Mapped[str] = mapped_column(String, default="en")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    last_alerted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class LostFoundSubscription(Base):
    """Telegram chats that explicitly opted into generic lost/found notices."""

    __tablename__ = "lost_found_subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chat_id: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    language: Mapped[str] = mapped_column(String, default="en")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class MatchCandidate(Base):
    """Bidirectional candidate match persisted on lost/found report creation."""

    __tablename__ = "match_candidates"
    __table_args__ = (
        UniqueConstraint("lost_id", "found_id", name="uq_match_candidate_pair"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lost_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    found_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String, default="pending")  # pending | confirmed | rejected
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
