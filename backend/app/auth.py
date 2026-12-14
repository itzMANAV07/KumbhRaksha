"""Operator authentication helpers."""
from __future__ import annotations

import secrets
from typing import Optional

from fastapi import Header, HTTPException

from app.config import settings


async def require_operator(
    x_operator_key: Optional[str] = Header(default=None, alias="X-Operator-Key"),
) -> None:
    """Validate X-Operator-Key against Settings.operator_api_key."""
    expected = settings.operator_api_key
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Operator API key is not configured",
        )
    if x_operator_key is None or not secrets.compare_digest(x_operator_key, expected):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing operator API key",
        )


async def require_sim_access(
    x_operator_key: Optional[str] = Header(default=None, alias="X-Operator-Key"),
) -> None:
    """Allow simulator controls in demo_mode; otherwise require operator auth."""
    if settings.demo_mode:
        return
    await require_operator(x_operator_key=x_operator_key)
