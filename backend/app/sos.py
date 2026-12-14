"""
SOS handling: nearest facility lookup and incident creation.
Implements AGENTS.md Section 7.6.
NOTE: This module must NEVER call the LLM.
"""
from __future__ import annotations
import math
from typing import Iterable, Optional

import re

EMERGENCY_FACILITY_TYPES: tuple[str, ...] = ("medical", "hospital", "police")

SOS_KEYWORDS_EN = {
    "help",
    "sos",
    "emergency",
    "ambulance",
    "fire",
    "bleeding",
    "collapsed",
    "unconscious",
    "heart attack",
    "cant breathe",
    "can't breathe",
    "stampede",
    "crushed",
}
SOS_KEYWORDS_HI = {
    "बचाओ",
    "मदद",
    "आपातकाल",
    "bachao",
    "madad",
    "aapatkal",
    "bacha lo",
    "bchao",
    "bachaao",
    "madat",
}
SOS_KEYWORDS_REGIONAL = {
    # Bengali
    "জরুরি", "বাঁচাও",
    # Marathi
    "मदत", "आपत्कालीन", "वाचवा",
    # Gujarati
    "કટોકટી", "બચાવો",
    # Telugu
    "అత్యవసర", "రక్షించండి",
    # Tamil
    "அவசர", "காப்பாற்று", "காப்பாற்றுங்கள்",
}
ALL_SOS_KEYWORDS = SOS_KEYWORDS_EN | SOS_KEYWORDS_HI | SOS_KEYWORDS_REGIONAL

_LATIN_KEYWORDS: tuple[str, ...] = tuple(
    sorted((k.lower() for k in ALL_SOS_KEYWORDS if k.isascii()), key=len, reverse=True)
)
_INDIC_KEYWORDS: frozenset[str] = frozenset(
    k.lower() for k in ALL_SOS_KEYWORDS if not k.isascii()
)
_LATIN_SOS_RE = re.compile(
    r"\b(?:"
    + "|".join(r"\s+".join(re.escape(part) for part in kw.split()) for kw in _LATIN_KEYWORDS)
    + r")\b"
)
_NON_SOS_SLASH_CMD_RE = re.compile(r"(?<!\S)/(?!sos\b)[a-z0-9_@/]+")


def is_sos(text: str) -> bool:
    """Return True if the message contains an SOS keyword or phrase."""
    lower = text.lower().replace("\u2019", "'")
    cleaned_latin = _NON_SOS_SLASH_CMD_RE.sub(" ", lower)
    if _LATIN_SOS_RE.search(cleaned_latin):
        return True
    indic_tokens = set(re.findall(r"[\w\u0900-\u0963\u0966-\u0DFF]+", lower))
    return bool(indic_tokens & _INDIC_KEYWORDS)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance in km."""
    R = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def find_nearest_facility(
    lat: float,
    lon: float,
    facilities: list[dict],
    types: Optional[Iterable[str]] = None,
) -> Optional[dict]:
    """Return the facility dict closest to (lat, lon), optionally filtered by type."""
    if types is not None:
        allowed = set(types)
        facilities = [f for f in facilities if f.get("type") in allowed]
    if not facilities:
        return None
    return min(
        facilities,
        key=lambda f: haversine_km(lat, lon, f["lat"], f["lon"]),
    )


def build_sos_reply(facility: Optional[dict], lat: float, lon: float) -> str:
    """Build the SOS reply message (no LLM, template only)."""
    if facility is None:
        return (
            "SOS received. No emergency facility available. "
            "Call 112 (police) or 108 (ambulance) yourself. This demo dispatches no responders."
        )
    dist = haversine_km(lat, lon, facility["lat"], facility["lon"])
    maps_link = f"https://maps.google.com/?q={facility['lat']},{facility['lon']}"
    fac_type = f" [{facility['type']}]" if facility.get("type") else ""
    return (
        f"SOS received. Nearest facility: {facility['name']}{fac_type} "
        f"({dist:.2f} km away). {maps_link} "
        "Call 112 (police) or 108 (ambulance) yourself. This demo dispatches no responders."
    )
