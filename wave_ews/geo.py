"""Geometry helpers: distances, local ENU projection, bearing rays, intersection.

All distances in kilometres. Bearings are compass degrees (0 = North, 90 = East).
A small flat-earth (equirectangular) approximation is used around a local
reference point; fine for the few-tens-of-km neighbourhoods we cluster over.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

try:
    import numpy as np
except ImportError:  # keep import-time failure obvious
    np = None  # type: ignore

EARTH_R = 6371.0  # km

COMPASS = {
    "N": 0.0,
    "NE": 45.0,
    "E": 90.0,
    "SE": 135.0,
    "S": 180.0,
    "SW": 225.0,
    "W": 270.0,
    "NW": 315.0,
}


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_R * math.asin(math.sqrt(a))


def enu(lat: float, lon: float, ref_lat: float, ref_lon: float) -> tuple[float, float]:
    """Project lat/lon to local east/north km around a reference point."""
    east = math.radians(lon - ref_lon) * EARTH_R * math.cos(math.radians(ref_lat))
    north = math.radians(lat - ref_lat) * EARTH_R
    return east, north


def enu_to_latlon(east: float, north: float, ref_lat: float, ref_lon: float) -> tuple[float, float]:
    """Inverse of :func:`enu`."""
    lat = ref_lat + math.degrees(north / EARTH_R)
    lon = ref_lon + math.degrees(east / (EARTH_R * math.cos(math.radians(ref_lat))))
    return lat, lon


def bearing_unit(bearing_deg: float) -> tuple[float, float]:
    """Compass bearing -> unit (east, north) vector."""
    r = math.radians(bearing_deg)
    return math.sin(r), math.cos(r)


def unit_to_bearing(east: float, north: float) -> float:
    """(east, north) vector -> compass bearing in [0, 360)."""
    return (math.degrees(math.atan2(east, north)) + 360.0) % 360.0


def nearest_compass(bearing_deg: float) -> str:
    """Round a bearing to the nearest 8-point compass label."""
    best, bestd = "N", 999.0
    for name, deg in COMPASS.items():
        d = abs((bearing_deg - deg + 180) % 360 - 180)
        if d < bestd:
            best, bestd = name, d
    return best


def intersect_rays(
    points: Sequence[tuple[float, float]],
    dirs: Sequence[tuple[float, float]],
) -> tuple[tuple[float, float] | None, float | None]:
    """Least-squares intersection of 2-D rays (observer points + direction vectors).

    Returns (point, rms_residual_km) or (None, None) if under-determined
    (e.g. all bearings parallel). Residual is the RMS perpendicular distance
    from the estimated point to the rays — a geometric-consistency measure.
    """
    if np is None or len(points) < 2:
        return None, None
    A = np.zeros((2, 2))
    b = np.zeros(2)
    lines = []
    for (px, py), (dx, dy) in zip(points, dirs, strict=False):
        d = np.array([dx, dy], dtype=float)
        n = np.linalg.norm(d)
        if n == 0:
            continue
        d /= n
        P = np.eye(2) - np.outer(d, d)  # projects onto perpendicular of d
        p = np.array([px, py], dtype=float)
        A += P
        b += P @ p
        lines.append((p, P))
    if len(lines) < 2 or abs(np.linalg.det(A)) < 1e-9:
        return None, None
    x = np.linalg.solve(A, b)
    res = sum(float((p - x) @ P @ (p - x)) for p, P in lines)
    rms = math.sqrt(res / len(lines))
    return (float(x[0]), float(x[1])), rms
