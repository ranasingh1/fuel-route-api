import math
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache

from fuelroute.models import FuelStation
from fuelroute.services.exceptions import StationDataMissing
from fuelroute.services.geo import haversine_miles
from fuelroute.services.routing import Route

SAMPLE_EVERY_MILES = 1.0


@dataclass(frozen=True)
class Station:
    id: int
    opis_id: str
    name: str
    address: str
    city: str
    state: str
    price: float
    lat: float
    lng: float


@dataclass(frozen=True)
class StationMatch:
    station: Station
    route_mile: float
    off_route_miles: float


@lru_cache(maxsize=1)
def all_stations() -> tuple[Station, ...]:
    rows = FuelStation.objects.values_list(
        "id", "opis_id", "name", "address", "city", "state", "price", "lat", "lng"
    )
    stations = tuple(
        Station(id=r[0], opis_id=r[1], name=r[2], address=r[3], city=r[4],
                state=r[5], price=float(r[6]), lat=r[7], lng=r[8])
        for r in rows
    )
    if not stations:
        raise StationDataMissing("No fuel stations loaded. Run: python manage.py load_fuel_data")
    return stations


def clear_station_cache() -> None:
    all_stations.cache_clear()


def _sample_route(route: Route) -> list[tuple[float, float, float]]:
    samples = []
    last_mile = -SAMPLE_EVERY_MILES
    for (lat, lng), mile in zip(route.points, route.miles_at):
        if mile - last_mile >= SAMPLE_EVERY_MILES:
            samples.append((lat, lng, mile))
            last_mile = mile
    end_lat, end_lng = route.points[-1]
    samples.append((end_lat, end_lng, route.miles_at[-1]))
    return samples


def stations_along_route(
    route: Route,
    max_distance_miles: float,
    stations: tuple[Station, ...] | None = None,
) -> list[StationMatch]:
    stations = all_stations() if stations is None else stations
    samples = _sample_route(route)

    # big enough that the 3x3 cells around a station cover max_distance
    cell = max(0.2, max_distance_miles / 25.0)
    grid: dict[tuple[int, int], list[tuple[float, float, float]]] = defaultdict(list)
    for s in samples:
        grid[(math.floor(s[0] / cell), math.floor(s[1] / cell))].append(s)

    lats = [p[0] for p in samples]
    lngs = [p[1] for p in samples]
    pad = cell
    min_lat, max_lat = min(lats) - pad, max(lats) + pad
    min_lng, max_lng = min(lngs) - pad, max(lngs) + pad

    matches = []
    for st in stations:
        if not (min_lat <= st.lat <= max_lat and min_lng <= st.lng <= max_lng):
            continue
        ci, cj = math.floor(st.lat / cell), math.floor(st.lng / cell)
        best_dist, best_mile = math.inf, 0.0
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for lat, lng, mile in grid.get((ci + di, cj + dj), ()):
                    d = haversine_miles(st.lat, st.lng, lat, lng)
                    if d < best_dist:
                        best_dist, best_mile = d, mile
        if best_dist <= max_distance_miles:
            matches.append(StationMatch(st, best_mile, best_dist))

    matches.sort(key=lambda m: m.route_mile)
    return matches
