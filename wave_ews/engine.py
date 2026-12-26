"""Clustering, scoring, triangulation and alert targeting.

Pipeline, run periodically over a recent window of reports:

    reports -> cluster_reports() -> [Cluster]
    each Cluster -> assess()      -> Assessment {score, tier, position, track}
    Assessment -> targets_for()   -> which subscribers get which alert level

The thresholds below are deliberately explicit and easy to tune; a real
deployment would calibrate them against logged true/false events.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import wave_ews.geo as geo
from wave_ews.models import Report, UserRec

# --- clustering knobs -------------------------------------------------------
DIST_EPS_KM = 8.0      # reports within this distance may join
TIME_EPS_S = 300.0     # ...and within this time gap
MAX_SPEED_KMH = 350.0  # link only if implied speed is physically plausible

# --- track plausibility -----------------------------------------------------
MIN_SPEED_KMH = 40.0
MAX_TRACK_SPEED_KMH = 320.0

# --- alert tiers ------------------------------------------------------------
WATCH_SCORE = 0.55
ALERT_SCORE = 0.72

# --- alert geofencing -------------------------------------------------------
CONE_LEAD_KM = 30.0    # warn "take cover" up to this far ahead along track
CONE_HALF_WIDTH_KM = 8.0
WATCH_RADIUS_KM = 60.0


# ---------------------------------------------------------------------------
# Clustering: single-link over space AND time, gated by implied speed.
# ---------------------------------------------------------------------------
def _linkable(a: Report, b: Report) -> bool:
    dt = abs(a.ts - b.ts)
    if dt > TIME_EPS_S:
        return False
    if a.lat is None or b.lat is None:
        return dt <= TIME_EPS_S  # no geometry: fall back to time-only
    d = geo.haversine(a.lat, a.lon, b.lat, b.lon)
    if d > DIST_EPS_KM:
        return False
    # speed gate: two detections of one object can't imply a silly speed
    if dt > 1.0:
        speed = d / (dt / 3600.0)
        if speed > MAX_SPEED_KMH:
            return False
    return True


def cluster_reports(reports: list[Report]) -> list[list[Report]]:
    """Union-find single-link clustering."""
    n = len(reports)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[ri] = rj

    for i in range(n):
        for j in range(i + 1, n):
            if _linkable(reports[i], reports[j]):
                union(i, j)

    groups: dict[int, list[Report]] = {}
    for i, r in enumerate(reports):
        groups.setdefault(find(i), []).append(r)
    return list(groups.values())


# ---------------------------------------------------------------------------
# Geometry over a cluster.
# ---------------------------------------------------------------------------
def triangulate(cluster: list[Report]) -> tuple[tuple[float, float] | None, float | None]:
    """Intersect available bearing rays -> (lat, lon), rms_km."""
    geoms = [r for r in cluster if r.has_geometry]
    if len(geoms) < 2:
        return None, None
    ref = geoms[0]
    pts, dirs = [], []
    for r in geoms:
        pts.append(geo.enu(r.lat, r.lon, ref.lat, ref.lon))
        dirs.append(geo.bearing_unit(r.bearing_deg))  # type: ignore[arg-type]
    xy, rms = geo.intersect_rays(pts, dirs)
    if xy is None:
        return None, None
    lat, lon = geo.enu_to_latlon(xy[0], xy[1], ref.lat, ref.lon)
    return (lat, lon), rms


@dataclass
class Track:
    heading_deg: float
    speed_kmh: float
    plausible: bool
    # latest estimated position (lat, lon) of the threat
    lat: float
    lon: float


def estimate_track(cluster: list[Report]) -> Track | None:
    """Rough motion estimate: split reports by median time, compare centroids.

    Assumes observers detect the object as it passes near them, so the centroid
    of the earlier observers vs. the later observers reveals the direction of
    travel. Coarse, but enough for a forward-warning cone.
    """
    located = [r for r in cluster if r.lat is not None]
    if len(located) < 2:
        return None
    located.sort(key=lambda r: r.ts)
    tmid = located[len(located) // 2].ts
    early = [r for r in located if r.ts <= tmid]
    late = [r for r in located if r.ts > tmid]
    if not early or not late:
        # all same timestamp bucket -> no motion info
        return None

    def centroid(rs):
        return (sum(r.lat for r in rs) / len(rs), sum(r.lon for r in rs) / len(rs))

    la0, lo0 = centroid(early)
    la1, lo1 = centroid(late)
    dt = (sum(r.ts for r in late) / len(late)) - (sum(r.ts for r in early) / len(early))
    if dt <= 0:
        return None
    dist = geo.haversine(la0, lo0, la1, lo1)
    speed = dist / (dt / 3600.0)
    e, nrt = geo.enu(la1, lo1, la0, lo0)
    heading = geo.unit_to_bearing(e, nrt)
    plausible = (MIN_SPEED_KMH <= speed <= MAX_TRACK_SPEED_KMH) and dist >= 0.5
    return Track(heading_deg=heading, speed_kmh=speed, plausible=plausible, lat=la1, lon=lo1)


# ---------------------------------------------------------------------------
# Scoring.
# ---------------------------------------------------------------------------
@dataclass
class Assessment:
    cluster: list[Report]
    n_reporters: int
    score: float
    tier: str                      # 'none' | 'watch' | 'alert'
    position: tuple[float, float] | None   # best (lat, lon) estimate
    rms_km: float | None
    track: Track | None
    key: str = ""                  # dedupe key for alerting


def assess(cluster: list[Report], users: dict[int, UserRec]) -> Assessment:
    reporters = {r.user_id for r in cluster}
    n = len(reporters)

    # factor 1: independent reporter count (single report -> 0)
    f_n = 1 - math.exp(-0.9 * (n - 1))

    # factor 2: reporter reputation
    reps = [users[u].reputation for u in reporters if u in users]
    f_rep = sum(reps) / len(reps) if reps else 0.5

    # factor 3: geometric consistency of bearings
    tri, rms = triangulate(cluster)
    # rms ~5 km -> ~0.37
    # unknown geometry: neutral-ish -> 0.35
    f_geo = math.exp(-rms / 5.0) if tri is not None and rms is not None else 0.35

    # factor 4: track plausibility
    track = estimate_track(cluster)
    if track is None:
        f_time = 0.5
    elif track.plausible:
        f_time = 1.0
    else:
        f_time = 0.35

    score = 0.45 * f_n + 0.15 * f_rep + 0.20 * f_geo + 0.20 * f_time

    # hard rule: never alert on a single reporter, whatever the maths says
    if n < 2:
        tier = "none"
    elif score >= ALERT_SCORE:
        tier = "alert"
    elif score >= WATCH_SCORE:
        tier = "watch"
    else:
        tier = "watch" if n >= 2 else "none"

    # best position: triangulation if we have it, else latest track centroid
    position = tri if tri is not None else (
        (track.lat, track.lon) if track is not None else None
    )

    t0 = min(r.ts for r in cluster)
    if position is not None:
        key = f"{round(position[0], 2)}:{round(position[1], 2)}:{int(t0 // 600)}"
    else:
        key = f"noxy:{int(t0 // 600)}:{n}"

    return Assessment(
        cluster=cluster, n_reporters=n, score=round(score, 3), tier=tier,
        position=position, rms_km=rms, track=track, key=key,
    )


def run(reports: list[Report], users: dict[int, UserRec]) -> list[Assessment]:
    """Cluster + assess a batch of reports, most confident first."""
    out = [assess(c, users) for c in cluster_reports(reports)]
    out.sort(key=lambda a: a.score, reverse=True)
    return out


# ---------------------------------------------------------------------------
# Alert targeting.
# ---------------------------------------------------------------------------
def targets_for(a: Assessment, users: list[UserRec]) -> dict[int, str]:
    """Map user_id -> 'alert' | 'watch' for one assessment.

    'alert' (take cover): users inside the forward cone of the track.
    'watch': other subscribers within WATCH_RADIUS_KM of the threat.
    """
    out: dict[int, str] = {}
    if a.position is None:
        return out
    tlat, tlon = a.position
    heading_u = None
    if a.track is not None and a.track.plausible:
        heading_u = geo.bearing_unit(a.track.heading_deg)

    for u in users:
        if u.lat is None:
            continue
        d = geo.haversine(tlat, tlon, u.lat, u.lon)
        level = None
        if heading_u is not None:
            e, nrt = geo.enu(u.lat, u.lon, tlat, tlon)
            along = e * heading_u[0] + nrt * heading_u[1]       # km ahead (+) / behind (-)
            cross = abs(e * heading_u[1] - nrt * heading_u[0])  # km off the track line
            if 0 < along <= CONE_LEAD_KM and cross <= CONE_HALF_WIDTH_KM:
                level = "alert"
        if level is None and d <= WATCH_RADIUS_KM:
            level = "watch"
        if level is not None:
            out[u.user_id] = level
    return out
