"""In-memory store for the prototype.

A single process-wide :data:`STORE` holds users and reports. This is fine for a
pilot; the production path is SQLite/Postgres with the same method surface so
the engine and bot don't change. Access is guarded by a lock because the bot is
async (cooperative) but the periodic job and handlers both touch the store.
"""

from __future__ import annotations

import itertools
import threading
import time

from wave_ews.models import Report, UserRec


class Store:
    def __init__(self) -> None:
        self.users: dict[int, UserRec] = {}
        self.reports: list[Report] = []
        self._ids = itertools.count(1)
        self.alerted_keys: set = set()  # dedupe fired alerts
        self._lock = threading.Lock()

    def get_user(self, uid: int, name: str = "") -> UserRec:
        with self._lock:
            u = self.users.get(uid)
            if u is None:
                u = UserRec(user_id=uid, name=name)
                self.users[uid] = u
            elif name and not u.name:
                u.name = name
            return u

    def set_location(self, uid: int, lat: float, lon: float) -> None:
        u = self.get_user(uid)
        with self._lock:
            u.lat, u.lon = lat, lon

    def add_report(
        self,
        user_id: int,
        sense: str,
        count: str,
        threat_type: str,
        distance_bucket: str,
        bearing_deg: float | None,
        lat: float | None,
        lon: float | None,
        ts: float | None = None,
    ) -> Report:
        with self._lock:
            r = Report(
                report_id=next(self._ids),
                user_id=user_id,
                ts=ts if ts is not None else time.time(),
                sense=sense,
                count=count,
                threat_type=threat_type,
                distance_bucket=distance_bucket,
                bearing_deg=bearing_deg,
                lat=lat,
                lon=lon,
            )
            self.reports.append(r)
            u = self.users.get(user_id)
            if u:
                u.reports_made += 1
            return r

    def recent(self, window_s: float, now: float | None = None) -> list[Report]:
        now = now if now is not None else time.time()
        with self._lock:
            return [r for r in self.reports if now - r.ts <= window_s]

    def subscribers_with_location(self) -> list[UserRec]:
        with self._lock:
            return [
                u
                for u in self.users.values()
                if u.subscribed and u.lat is not None and u.lon is not None
            ]


STORE = Store()
