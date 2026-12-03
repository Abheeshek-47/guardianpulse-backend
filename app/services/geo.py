"""GPS helpers: distance, speed, motion state and Google Maps links."""
import math
from datetime import datetime

from app.config import get_settings

EARTH_RADIUS_M = 6_371_000.0


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in metres between two GPS points."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def speed_between(lat1, lng1, t1: datetime, lat2, lng2, t2: datetime) -> float | None:
    dt = (t2 - t1).total_seconds()
    if dt <= 0:
        return None
    return haversine_m(lat1, lng1, lat2, lng2) / dt


def motion_state(speed_mps: float | None) -> str:
    """still / walking / vehicle from speed. Thresholds are in settings (assumption: tuned by hand)."""
    if speed_mps is None:
        return "unknown"
    s = get_settings()
    if speed_mps < s.still_max_mps:
        return "still"
    if speed_mps <= s.walking_max_mps:
        return "walking"
    return "vehicle"


def maps_link(lat: float, lng: float) -> str:
    return f"https://www.google.com/maps?q={lat:.6f},{lng:.6f}"


def hospitals_link(lat: float, lng: float) -> str:
    return f"https://www.google.com/maps/search/hospitals/@{lat:.6f},{lng:.6f},14z"


def describe_age(seconds: float | None) -> str:
    if seconds is None:
        return "unknown age"
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds} s ago"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    return f"{seconds // 3600} h {(seconds % 3600) // 60} min ago"
