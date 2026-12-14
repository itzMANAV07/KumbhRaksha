"""Privacy helpers for log redaction and anonymized identifiers."""
from __future__ import annotations

import hashlib


def anon(chat_id: str | int) -> str:
    """Return the first 8 hex characters of SHA-256(chat_id)."""
    return hashlib.sha256(str(chat_id).encode("utf-8")).hexdigest()[:8]
