"""Core data records shared by the bot and the scoring engine."""
from __future__ import annotations

from dataclasses import dataclass

# Representative distance (km) for each coarse bucket, used in geometry.
DISTANCE_KM = {"<1 km": 0.5, "1-3 km": 2.0, ">3 km": 5.0, "unsure": None}


@dataclass
class Report:
    report_id: int
    user_id: int
    ts: float                      # unix seconds
    sense: str                     # 'heard' | 'saw' | 'both'
    count: str                     # '1' | '2-3' | '4+' | 'swarm' | 'unsure'
    threat_type: str               # 'drone' | 'missile' | 'unsure'
    distance_bucket: str           # key into DISTANCE_KM
    bearing_deg: float | None   # compass deg from observer toward threat; None if unsure
    lat: float | None
    lon: float | None

    @property
    def distance_km(self) -> float | None:
        return DISTANCE_KM.get(self.distance_bucket)

    @property
    def has_geometry(self) -> bool:
        return self.lat is not None and self.lon is not None and self.bearing_deg is not None


@dataclass
class UserRec:
    user_id: int
    name: str = ""
    lat: float | None  = None
    lon: float | None = None
    reputation: float = 0.5        # 0..1, grows with corroborated reports
    reports_made: int = 0
    reports_confirmed: int = 0
    subscribed: bool = True        # receives alerts
