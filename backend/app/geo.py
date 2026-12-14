"""
Pure-Python point-in-polygon helpers on GeoJSON zone geometries ([lon, lat] order).
No external geospatial dependency required.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional, Sequence


def _point_on_segment(
    px: float,
    py: float,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    eps: float = 1e-12,
) -> bool:
    cross = (px - x1) * (y2 - y1) - (py - y1) * (x2 - x1)
    if abs(cross) > eps:
        return False
    return (
        min(x1, x2) - eps <= px <= max(x1, x2) + eps
        and min(y1, y2) - eps <= py <= max(y1, y2) + eps
    )


def point_in_ring(lat: float, lon: float, ring: Sequence[Sequence[float]]) -> bool:
    """Ray-casting check for (lat, lon) inside a GeoJSON linear ring of [lon, lat] vertices."""
    if len(ring) < 3:
        return False
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = float(ring[i][0]), float(ring[i][1])
        xj, yj = float(ring[j][0]), float(ring[j][1])
        if _point_on_segment(lon, lat, xi, yi, xj, yj):
            return True
        if (yi > lat) != (yj > lat):
            x_intersect = (xj - xi) * (lat - yi) / (yj - yi) + xi
            if lon < x_intersect:
                inside = not inside
        j = i
    return inside


def point_in_geometry(lat: float, lon: float, geometry: dict[str, Any]) -> bool:
    """Return True if (lat, lon) lies inside a GeoJSON Polygon or MultiPolygon."""
    geom_type = geometry.get("type")
    coords = geometry.get("coordinates") or []
    if geom_type == "Polygon":
        if not coords or not point_in_ring(lat, lon, coords[0]):
            return False
        return not any(point_in_ring(lat, lon, hole) for hole in coords[1:])
    if geom_type == "MultiPolygon":
        for poly in coords:
            if poly and point_in_ring(lat, lon, poly[0]) and not any(
                point_in_ring(lat, lon, hole) for hole in poly[1:]
            ):
                return True
    return False


def _extract_geometry(zone: Any) -> Optional[dict[str, Any]]:
    if isinstance(zone, dict):
        if "geometry" in zone and isinstance(zone["geometry"], dict):
            return zone["geometry"]
        if "type" in zone and "coordinates" in zone:
            return zone
        return None
    geom = getattr(zone, "geometry", None)
    return geom if isinstance(geom, dict) else None


def zone_for_point(lat: float, lon: float, zones: Iterable[Any]) -> Optional[Any]:
    """Return the first zone whose GeoJSON polygon contains (lat, lon), or None."""
    for zone in zones:
        geometry = _extract_geometry(zone)
        if geometry is None:
            continue
        try:
            if point_in_geometry(lat, lon, geometry):
                return zone
        except Exception:
            continue
    return None
