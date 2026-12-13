import json
from functools import lru_cache
from pathlib import Path

BORDER_FILE = Path(__file__).resolve().parents[2] / "data" / "us_border.json"


@lru_cache(maxsize=1)
def _polygons() -> list[tuple[tuple[float, float, float, float], list[list[float]]]]:
    rings = json.loads(BORDER_FILE.read_text())
    out = []
    for ring in rings:
        lngs = [p[0] for p in ring]
        lats = [p[1] for p in ring]
        out.append(((min(lngs), min(lats), max(lngs), max(lats)), ring))
    return out


def _point_in_ring(lng: float, lat: float, ring: list[list[float]]) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > lat) != (yj > lat) and lng < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def inside_usa(lat: float, lng: float) -> bool:
    for (min_lng, min_lat, max_lng, max_lat), ring in _polygons():
        if min_lng <= lng <= max_lng and min_lat <= lat <= max_lat and _point_in_ring(lng, lat, ring):
            return True
    return False
