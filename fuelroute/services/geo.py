import math
import re

EARTH_RADIUS_MILES = 3958.8


def haversine_miles(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(a))


def place_key(name: str) -> str:
    # 'St. Louis', 'Saint Louis' and 'st louis' should all match
    name = name.strip().lower()
    name = re.sub(r"^(saint|st\.?)\s+", "st ", name)
    name = re.sub(r"^(fort|ft\.?)\s+", "fort ", name)
    name = re.sub(r"\b(mount|mt\.?)\s+", "mount ", name)
    name = re.sub(r"[^a-z0-9 ]", "", name)
    return re.sub(r"\s+", " ", name).strip()
