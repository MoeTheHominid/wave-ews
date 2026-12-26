"""Offline simulation of the scoring engine. No Telegram needed.

Flies simulated drones past simulated observers, turns what the observers notice
into noisy reports, runs the engine, and compares its estimates with where the
drones really were.

    python simulate.py                                  # the defaults: one drone flying south
    python simulate.py scenarios/two_drones_spoof.json  # a scenario file

A scenario file is JSON with any of the keys in DEFAULTS below; anything left
out keeps its default. See the scenarios/ folder for examples.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import random
import time

import wave_ews.engine as engine
import wave_ews.geo as geo
from wave_ews.models import UserRec
from wave_ews.storage import Store

INTERVAL_S = 20  # observers get a chance to notice a drone every 20 s

DEFAULTS = {
    "seed": 7,  # same seed = same run
    # Each drone flies a straight line ("start": [lat, lon], "heading": degrees or
    # "NE" etc., "duration_s") or through "waypoints": [[lat, lon], ...], at
    # "speed_kmh". Optional "start_offset_s" delays its launch.
    "drones": [{"start": [15.78, 32.55], "heading": "S", "speed_kmh": 180, "duration_s": 300}],
    # Observers: "corridor" = along the first drone's path, alternating sides;
    # "grid" = square grid around the middle of that path; "points" = observer_points.
    "layout": "corridor",
    "observers": 6,
    "spacing_km": 2.2,
    "offset_km": 1.6,  # corridor: distance to the side of the path
    "observer_points": [],  # points layout: [[lat, lon], ...]
    "range_km": 4.0,  # how far away an observer can notice a drone
    "prob": 0.6,  # chance an observer in range reports it, every 20 s
    "bearing_noise_deg": 15,  # direction guesses are off by up to ± this
    "false_reports": 1,  # stray single reports scattered around (thunder, generators)
    "spoof": 0,  # fake accounts all reporting the same spot
    "spoof_at": None,  # [lat, lon]; default is 15 km west of the path's middle
    "engine": {},  # engine.py constants to override, e.g. {"ALERT_SCORE": 0.8}
}


def parse_heading(h) -> float:
    """Degrees (0 = N, 90 = E) or a compass label like NE."""
    if str(h).upper() in geo.COMPASS:
        return geo.COMPASS[str(h).upper()]
    try:
        return float(h) % 360
    except ValueError:
        raise SystemExit(
            f"bad heading {h!r}: use degrees or one of {', '.join(geo.COMPASS)}"
        ) from None


class Drone:
    """A drone flying through a list of points at constant speed."""

    def __init__(self, idx: int, cfg: dict):
        self.idx = idx
        self.speed = float(cfg.get("speed_kmh", 180))
        self.launch = float(cfg.get("start_offset_s", 0))
        pts = cfg.get("waypoints")
        if not pts:  # straight line: turn start + heading + duration into two points
            lat, lon = cfg["start"]
            km = self.speed * float(cfg.get("duration_s", 300)) / 3600
            e, n = geo.bearing_unit(parse_heading(cfg.get("heading", "S")))
            pts = [(lat, lon), geo.enu_to_latlon(e * km, n * km, lat, lon)]
        pts = [tuple(p) for i, p in enumerate(pts) if i == 0 or tuple(p) != tuple(pts[i - 1])]
        if len(pts) < 2 or self.speed <= 0:
            raise SystemExit(f"drone {idx}: needs a path with 2+ distinct points and speed > 0")

        # work in flat km around the first point; cum[i] = distance flown at point i
        self.ref = pts[0]
        self.xy = [geo.enu(lat, lon, *self.ref) for lat, lon in pts]
        self.cum = [0.0]
        for a, b in zip(self.xy, self.xy[1:], strict=False):
            self.cum.append(self.cum[-1] + math.dist(a, b))
        self.length = self.cum[-1]
        self.duration = self.length / self.speed * 3600

    def at(self, km: float):
        """(lat, lon, heading) after flying km along the path. Past the end it
        keeps going along the last leg, which the corridor layout relies on."""
        i = next((i for i in range(len(self.xy) - 1) if km <= self.cum[i + 1]), len(self.xy) - 2)
        (x0, y0), (x1, y1) = self.xy[i], self.xy[i + 1]
        f = (km - self.cum[i]) / (self.cum[i + 1] - self.cum[i])
        lat, lon = geo.enu_to_latlon(x0 + f * (x1 - x0), y0 + f * (y1 - y0), *self.ref)
        return lat, lon, geo.unit_to_bearing(x1 - x0, y1 - y0)

    def at_time(self, t: float):
        """Position t seconds after launch."""
        return self.at(self.speed * min(max(t, 0), self.duration) / 3600)


def place_observers(cfg: dict, drone: Drone) -> list:
    n, sp = int(cfg["observers"]), float(cfg["spacing_km"])
    if cfg["layout"] == "points":
        if not cfg["observer_points"]:
            raise SystemExit("layout 'points' needs observer_points")
        return [tuple(p) for p in cfg["observer_points"]]
    if cfg["layout"] == "grid":
        lat0, lon0, _ = drone.at(drone.length / 2)
        side = math.ceil(math.sqrt(n))
        mid = (side - 1) / 2
        return [
            geo.enu_to_latlon((i % side - mid) * sp, (mid - i // side) * sp, lat0, lon0)
            for i in range(n)
        ]
    if cfg["layout"] == "corridor":
        pts = []
        for i in range(n):
            lat, lon, hdg = drone.at((i + 1) * sp)
            e, nn = geo.bearing_unit(hdg + 90)
            side = float(cfg["offset_km"]) * (1 if i % 2 else -1)
            pts.append(geo.enu_to_latlon(e * side, nn * side, lat, lon))
        return pts
    raise SystemExit(f"unknown layout {cfg['layout']!r}: use corridor, grid or points")


def simulate(cfg: dict, now: float):
    """Generate all reports. Returns the store, drones, observers, a map of
    report id -> where it came from ("drone 1", "false", "spoof"), and the start time."""
    rng = random.Random(cfg["seed"])
    store, source = Store(), {}
    drones = [Drone(i + 1, d) for i, d in enumerate(cfg["drones"])]
    if not drones:
        raise SystemExit("no drones in the scenario")
    t0 = now - max(d.launch + d.duration for d in drones)
    window = now - t0

    def add(uid, lat, lon, ts, bearing, bucket, label):
        store.users.setdefault(uid, UserRec(user_id=uid, lat=lat, lon=lon))
        r = store.add_report(
            user_id=uid,
            sense="both",
            count="1",
            threat_type="drone",
            distance_bucket=bucket,
            bearing_deg=bearing,
            lat=lat,
            lon=lon,
            ts=ts,
        )
        source[r.report_id] = label

    # real sightings: every 20 s, each observer in range may report the drone
    observers = place_observers(cfg, drones[0])
    noise = float(cfg["bearing_noise_deg"])
    for d in drones:
        for k in range(int(d.duration // INTERVAL_S) + 1):
            dlat, dlon, _ = d.at_time(k * INTERVAL_S)
            for i, (olat, olon) in enumerate(observers):
                dist = geo.haversine(olat, olon, dlat, dlon)
                if dist > cfg["range_km"] or rng.random() >= cfg["prob"]:
                    continue
                true_bearing = geo.unit_to_bearing(*geo.enu(dlat, dlon, olat, olon))
                bearing = (true_bearing + rng.uniform(-noise, noise)) % 360
                bucket = "<1 km" if dist < 1 else "1-3 km" if dist < 3 else ">3 km"
                add(
                    1000 + i,
                    olat,
                    olon,
                    t0 + d.launch + k * INTERVAL_S,
                    bearing,
                    bucket,
                    f"drone {d.idx}",
                )

    # stray reports anywhere within ±30 km of the first path's middle, no direction
    mid_lat, mid_lon, _ = drones[0].at(drones[0].length / 2)
    for i in range(int(cfg["false_reports"])):
        lat, lon = geo.enu_to_latlon(rng.uniform(-30, 30), rng.uniform(-30, 30), mid_lat, mid_lon)
        add(2000 + i, lat, lon, t0 + rng.uniform(0, window), None, "unsure", "false")

    # spoofers: fake accounts within 1 km of one spot, within 30 s, random directions
    slat, slon = cfg["spoof_at"] or geo.enu_to_latlon(-15, 0, mid_lat, mid_lon)
    for i in range(int(cfg["spoof"])):
        lat, lon = geo.enu_to_latlon(rng.uniform(-0.5, 0.5), rng.uniform(-0.5, 0.5), slat, slon)
        add(
            5000 + i,
            lat,
            lon,
            t0 + 0.7 * window + rng.uniform(0, 30),
            rng.uniform(0, 360),
            "<1 km",
            "spoof",
        )

    return store, drones, observers, source, t0


def print_results(cfg, store, drones, observers, source, t0):
    print(
        f"Scenario: {len(drones)} drone(s), {len(observers)} observers ({cfg['layout']}), "
        f"seed {cfg['seed']}"
    )
    for d in drones:
        print(
            f"  drone {d.idx}: {d.length:.1f} km at {d.speed:.0f} km/h "
            f"({d.duration / 60:.1f} min), starts heading {geo.nearest_compass(d.at(0)[2])}"
        )
    reports = store.reports
    print(f"Reports: {len(reports)} from {len({r.user_id for r in reports})} reporters\n")

    rank = ["none", "watch", "alert"]
    best = {}  # "drone N" -> best tier any cluster reached for it
    false_alarms = 0
    print("Clusters:")
    for a in engine.run(reports, store.users):
        pos = f"{a.position[0]:.4f},{a.position[1]:.4f}" if a.position else "unknown"
        track = "unknown"
        if a.track and a.track.plausible:
            track = (
                f"{geo.nearest_compass(a.track.heading_deg)} ({a.track.heading_deg:.0f}°) "
                f"@ {a.track.speed_kmh:.0f} km/h"
            )
        print(
            f"[{a.tier.upper():5}] score={a.score:<5} reporters={a.n_reporters} "
            f"pos={pos} track={track}"
        )

        labels = [source[r.report_id] for r in a.cluster]
        drone_labels = [lab for lab in labels if lab.startswith("drone")]
        if not drone_labels:
            print(f"        truth: no drone ({', '.join(sorted(set(labels)))} reports only)")
            false_alarms += a.tier != "none"
            continue
        for lab in set(drone_labels):
            best[lab] = max(best.get(lab, "none"), a.tier, key=rank.index)

        # compare with the drone most of the reports came from, at their average time
        main = max(set(drone_labels), key=drone_labels.count)
        d = drones[int(main.split()[1]) - 1]
        times = [r.ts for r in a.cluster if source[r.report_id] == main]
        lat, lon, hdg = d.at_time(sum(times) / len(times) - t0 - d.launch)
        truth = [main]
        if a.position:
            truth.append(f"pos err {geo.haversine(*a.position, lat, lon):.2f} km")
        if a.track and a.track.plausible:
            truth.append(f"heading err {abs((a.track.heading_deg - hdg + 180) % 360 - 180):.0f}°")
            truth.append(f"speed err {a.track.speed_kmh - d.speed:+.0f} km/h")
        print("        truth: " + " · ".join(truth))

    print("\nVerdict:")
    for d in drones:
        tier = best.get(f"drone {d.idx}")
        if tier is None:
            print(f"  drone {d.idx}: MISSED (no reports)")
        else:
            print(
                f"  drone {d.idx}: {'DETECTED' if tier != 'none' else 'NOT RAISED'}, "
                f"best tier {tier.upper()}"
            )
    print(f"  false alarms (watch or alert with no drone): {false_alarms}")


def main():
    p = argparse.ArgumentParser(description="Offline simulation of the drone early-warning engine.")
    p.add_argument(
        "scenario",
        nargs="?",
        help="JSON file with settings (same keys as DEFAULTS in simulate.py); "
        "leave out to use the defaults",
    )
    args = p.parse_args()

    cfg = copy.deepcopy(DEFAULTS)
    if args.scenario:
        try:
            with open(args.scenario) as f:
                scenario = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            raise SystemExit(f"can't read {args.scenario}: {e}") from None
        unknown = set(scenario) - set(DEFAULTS)
        if unknown:
            raise SystemExit(f"unknown setting(s) in {args.scenario}: {', '.join(sorted(unknown))}")
        cfg.update(scenario)

    for key, value in cfg["engine"].items():
        if not (key.isupper() and hasattr(engine, key)):
            raise SystemExit(f"unknown engine constant {key!r}")
        setattr(engine, key, float(value))

    print_results(cfg, *simulate(cfg, time.time()))


if __name__ == "__main__":
    main()
