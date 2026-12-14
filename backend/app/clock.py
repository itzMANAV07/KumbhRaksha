"""Shared UTC clock helper."""
from __future__ import annotations

from datetime import datetime, timezone


def utc_now() -> datetime:
    """Return current UTC time (naive UTC for SQLite DateTime compatibility)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
