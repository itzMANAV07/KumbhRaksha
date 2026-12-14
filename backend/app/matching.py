"""
Lost-and-found scoring with synonym normalization, gender/clothing gates,
and age-band decay.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from app.clock import utc_now
from app.matching_norm import (
    normalize_color,
    normalize_garment,
    normalize_gender,
    normalize_height_band,
    normalize_marks_tokens,
)
from app.schemas import MatchResult


MATCH_THRESHOLD = 0.6
TOP_K = 3
KNOWN_GENDERS = frozenset({"male", "female", "other"})


def clothing_match(
    lost_color: Optional[str],
    lost_garment: Optional[str],
    found_color: Optional[str],
    found_garment: Optional[str],
) -> float:
    norm_lc = normalize_color(lost_color)
    norm_fc = normalize_color(found_color)
    if not norm_lc or not norm_fc:
        return 0.0
    color_match = norm_lc == norm_fc
    norm_lg = normalize_garment(lost_garment)
    norm_fg = normalize_garment(found_garment)
    garment_match = bool(norm_lg and norm_fg and norm_lg == norm_fg)
    if color_match and garment_match:
        return 1.0
    if color_match:
        return 0.5
    return 0.0


def age_match(lost_age: Optional[int], found_age: Optional[int]) -> float:
    """
    Age similarity using pilgrimage age bands:
    - child (<=12): full score within 1 year, falling linearly to 0 at 4 years
    - teen (13-19): full score within 2 years, falling linearly to 0 at 6 years
    - adult (>=20): full score within 5 years, falling linearly to 0 at 15 years
    """
    if lost_age is None or found_age is None:
        return 0.0
    diff = abs(lost_age - found_age)
    ref_age = min(lost_age, found_age)
    if ref_age <= 12:
        if diff <= 1:
            return 1.0
        return max(0.0, (4.0 - diff) / 3.0)
    if ref_age <= 19:
        if diff <= 2:
            return 1.0
        return max(0.0, (6.0 - diff) / 4.0)
    if diff <= 5:
        return 1.0
    return max(0.0, (15.0 - diff) / 10.0)


def gender_match(lost_gender: Optional[str], found_gender: Optional[str]) -> float:
    lg = normalize_gender(lost_gender)
    fg = normalize_gender(found_gender)
    if lg in KNOWN_GENDERS and fg in KNOWN_GENDERS:
        return 1.0 if lg == fg else 0.0
    return 0.0


def location_proximity(
    lost_zone: Optional[str],
    found_zone: Optional[str],
    adjacency_map: dict[str, list[str]],
) -> float:
    if not lost_zone or not found_zone:
        return 0.0
    if lost_zone == found_zone:
        return 1.0
    if found_zone in adjacency_map.get(lost_zone, []):
        return 0.5
    return 0.0


def time_proximity(lost_at: datetime, found_at: datetime) -> float:
    hours = abs((lost_at - found_at).total_seconds()) / 3600
    if hours <= 1.0:
        return 1.0
    return max(0.0, 1.0 - hours / 6.0)


def marks_and_height_match(
    lost_height: Optional[str],
    lost_marks: Optional[str],
    found_height: Optional[str],
    found_marks: Optional[str],
) -> float:
    lh = normalize_height_band(lost_height)
    fh = normalize_height_band(found_height)
    height_score = 1.0 if (lh and fh and lh == fh) else 0.0

    lm_tokens = normalize_marks_tokens(lost_marks)
    fm_tokens = normalize_marks_tokens(found_marks)
    if lm_tokens and fm_tokens:
        marks_score = len(lm_tokens & fm_tokens) / len(lm_tokens | fm_tokens)
    else:
        marks_score = 0.0
    return 0.5 * height_score + 0.5 * marks_score


def score_pair(
    lost: dict,
    found: dict,
    adjacency_map: dict[str, list[str]],
) -> tuple[float, dict[str, float]]:
    lg = normalize_gender(lost.get("gender"))
    fg = normalize_gender(found.get("gender"))
    if lg in KNOWN_GENDERS and fg in KNOWN_GENDERS and lg != fg:
        return 0.0, {
            "clothing_match": 0.0,
            "age_match": 0.0,
            "gender_match": 0.0,
            "location_proximity": 0.0,
            "time_proximity": 0.0,
            "marks_height_match": 0.0,
        }

    cm = clothing_match(
        lost.get("clothing_color"), lost.get("clothing_garment"),
        found.get("clothing_color"), found.get("clothing_garment"),
    )
    am = age_match(lost.get("age"), found.get("age"))
    gm = gender_match(lost.get("gender"), found.get("gender"))
    lp = location_proximity(lost.get("zone_id"), found.get("zone_id"), adjacency_map)
    tp = time_proximity(
        lost.get("reported_at") or utc_now(),
        found.get("reported_at") or utc_now(),
    )
    mh = marks_and_height_match(
        lost.get("height_band"), lost.get("distinguishing_marks"),
        found.get("height_band"), found.get("distinguishing_marks"),
    )

    total = 0.30 * cm + 0.20 * am + 0.15 * gm + 0.15 * lp + 0.10 * tp + 0.10 * mh
    breakdown = {
        "clothing_match": round(cm, 3),
        "age_match": round(am, 3),
        "gender_match": round(gm, 3),
        "location_proximity": round(lp, 3),
        "time_proximity": round(tp, 3),
        "marks_height_match": round(mh, 3),
    }
    return round(total, 4), breakdown


def find_matches(
    lost_report: dict,
    found_reports: list[dict],
    adjacency_map: dict[str, list[str]],
) -> list[MatchResult]:
    """Score all open found reports against a lost report, apply threshold & clothing gate, return top-K."""
    results = []
    for found in found_reports:
        if found.get("status") != "open":
            continue
        score, breakdown = score_pair(lost_report, found, adjacency_map)
        if score < MATCH_THRESHOLD or breakdown["clothing_match"] <= 0.0:
            continue
        results.append(
            MatchResult(
                found_report_id=found["id"],
                score=score,
                score_breakdown=breakdown,
                name=found.get("name"),
                age=found.get("age"),
                gender=found.get("gender"),
                height_band=found.get("height_band"),
                language_spoken=found.get("language_spoken"),
                distinguishing_marks=found.get("distinguishing_marks"),
                clothing_color=found.get("clothing_color"),
                clothing_garment=found.get("clothing_garment"),
                zone_id=found.get("zone_id"),
                reported_at=found.get("reported_at") or utc_now(),
            )
        )
    results.sort(key=lambda r: r.score, reverse=True)
    return results[:TOP_K]


def find_candidate_pairs(
    report: dict,
    opposite_reports: list[dict],
    adjacency_map: dict[str, list[str]],
) -> list[tuple[int, int, float]]:
    """
    Match a newly created lost or found report against open opposite reports and return
    (lost_id, found_id, score) tuples meeting MATCH_THRESHOLD and clothing_match > 0.
    """
    pairs: list[tuple[int, int, float]] = []
    is_lost = report.get("type") == "lost"
    for other in opposite_reports:
        if other.get("status") != "open":
            continue
        lost_dict, found_dict = (report, other) if is_lost else (other, report)
        score, breakdown = score_pair(lost_dict, found_dict, adjacency_map)
        if score >= MATCH_THRESHOLD and breakdown["clothing_match"] > 0.0:
            pairs.append((lost_dict["id"], found_dict["id"], score))
    pairs.sort(key=lambda item: item[2], reverse=True)
    return pairs
