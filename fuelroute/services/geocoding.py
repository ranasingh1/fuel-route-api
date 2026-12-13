import hashlib
import logging
import re
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

from fuelroute.models import Place
from fuelroute.services.border import inside_usa
from fuelroute.services.exceptions import LocationNotFound, LocationOutsideUSA
from fuelroute.services.geo import haversine_miles, place_key

log = logging.getLogger(__name__)

LATLNG_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")
CITY_STATE_RE = re.compile(r"^\s*(?P<city>[A-Za-z .'\-]+?)\s*,?\s+(?P<state>[A-Za-z]{2})\s*(?:,?\s*(?:usa|us|united states))?\s*$", re.IGNORECASE)

# the 1:20M outline is rough on the coast, so allow points near a US town
COAST_TOLERANCE_MILES = 5.0


@dataclass(frozen=True)
class Location:
    query: str
    label: str
    lat: float
    lng: float
    source: str


def _near_us_place(lat: float, lng: float) -> bool:
    box = 0.1  # ~7 miles of latitude
    nearby = Place.objects.filter(
        lat__range=(lat - box, lat + box), lng__range=(lng - box * 1.5, lng + box * 1.5)
    ).values_list("lat", "lng")
    return any(haversine_miles(lat, lng, plat, plng) <= COAST_TOLERANCE_MILES for plat, plng in nearby)


def _check_in_usa(lat: float, lng: float, query: str) -> None:
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise LocationNotFound(f"'{query}' is not a valid latitude,longitude pair.")
    if not (inside_usa(lat, lng) or _near_us_place(lat, lng)):
        raise LocationOutsideUSA(f"'{query}' is outside the USA.")


def _from_local_places(query: str) -> Location | None:
    m = CITY_STATE_RE.match(query)
    if not m:
        return None
    place = (
        Place.objects.filter(name_key=place_key(m["city"]), state=m["state"].upper())
        .only("name", "state", "lat", "lng")
        .first()
    )
    if place is None:
        return None
    return Location(query, f"{place.name}, {place.state}", place.lat, place.lng, "local")


def _from_nominatim(query: str) -> Location:
    cfg = settings.FUEL_ROUTE
    cache_key = "geocode:" + hashlib.sha1(place_key(query).encode()).hexdigest()
    cached = cache.get(cache_key)
    if cached:
        return Location(query, *cached, source="nominatim")

    try:
        resp = requests.get(
            f"{cfg['NOMINATIM_BASE_URL']}/search",
            params={"q": query, "format": "json", "limit": 1, "countrycodes": "us"},
            headers={"User-Agent": cfg["HTTP_USER_AGENT"]},
            timeout=cfg["HTTP_TIMEOUT_SECONDS"],
        )
        resp.raise_for_status()
        hits = resp.json()
    except (requests.RequestException, ValueError) as exc:
        log.warning("geocoding failed for %r: %s", query, exc)
        raise LocationNotFound(f"Could not geocode '{query}' right now.") from exc

    if not hits:
        raise LocationNotFound(f"Could not find '{query}' in the USA.")

    hit = hits[0]
    label, lat, lng = hit.get("display_name", query), float(hit["lat"]), float(hit["lon"])
    cache.set(cache_key, (label, lat, lng), timeout=60 * 60 * 24 * 7)
    return Location(query, label, lat, lng, "nominatim")


def resolve_location(query: str) -> Location:
    query = (query or "").strip()
    if not query:
        raise LocationNotFound("Location is empty.")

    m = LATLNG_RE.match(query)
    if m:
        lat, lng = float(m.group(1)), float(m.group(2))
        _check_in_usa(lat, lng, query)
        return Location(query, f"{lat:.5f}, {lng:.5f}", lat, lng, "coordinates")

    return _from_local_places(query) or _from_nominatim(query)
