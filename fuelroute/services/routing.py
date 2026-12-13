
import logging
from dataclasses import dataclass

import requests
from django.conf import settings

from fuelroute.services.exceptions import NoRouteFound, RoutingFailed
from fuelroute.services.geo import haversine_miles

log = logging.getLogger(__name__)

METERS_PER_MILE = 1609.344


@dataclass
class Route:
    distance_miles: float
    duration_seconds: float
    points: list[tuple[float, float]]  # (lat, lng)
    miles_at: list[float]


def fetch_route(start_lat: float, start_lng: float, end_lat: float, end_lng: float) -> Route:
    cfg = settings.FUEL_ROUTE
    url = (
        f"{cfg['OSRM_BASE_URL']}/route/v1/driving/"
        f"{start_lng:.6f},{start_lat:.6f};{end_lng:.6f},{end_lat:.6f}"
    )
    try:
        resp = requests.get(
            url,
            # polyline6 is a lot smaller than geojson
            params={"overview": "full", "geometries": "polyline6", "steps": "false"},
            headers={"User-Agent": cfg["HTTP_USER_AGENT"]},
            timeout=cfg["HTTP_TIMEOUT_SECONDS"],
        )
        data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        log.warning("routing request failed: %s", exc)
        raise RoutingFailed("Routing service is unavailable, try again shortly.") from exc

    if data.get("code") != "Ok" or not data.get("routes"):
        if data.get("code") in {"NoRoute", "NoSegment"}:
            raise NoRouteFound("No drivable route between these locations.")
        raise RoutingFailed(f"Routing service error: {data.get('message') or data.get('code')}")

    best = data["routes"][0]
    points = decode_polyline(best["geometry"], precision=6)
    return build_route(points, best["distance"] / METERS_PER_MILE, best["duration"])


def decode_polyline(encoded: str, precision: int = 6) -> list[tuple[float, float]]:
    factor = 10 ** precision
    points, index, lat, lng = [], 0, 0, 0
    while index < len(encoded):
        deltas = []
        for _ in range(2):
            shift = result = 0
            while True:
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lng += deltas[1]
        points.append((lat / factor, lng / factor))
    return points


def build_route(points: list[tuple[float, float]], distance_miles: float, duration_seconds: float) -> Route:
    cumulative = [0.0]
    for (lat1, lng1), (lat2, lng2) in zip(points, points[1:]):
        cumulative.append(cumulative[-1] + haversine_miles(lat1, lng1, lat2, lng2))

    # scale to OSRM's distance so mile markers match it
    straight_total = cumulative[-1] or 1.0
    scale = distance_miles / straight_total if distance_miles else 1.0
    return Route(
        distance_miles=distance_miles,
        duration_seconds=duration_seconds,
        points=points,
        miles_at=[m * scale for m in cumulative],
    )


def simplify_for_output(route: Route, max_points: int = 1500) -> list[list[float]]:
    pts = route.points
    step = max(1, len(pts) // max_points)
    thinned = pts[::step]
    if thinned[-1] != pts[-1]:
        thinned.append(pts[-1])
    return [[round(lng, 5), round(lat, 5)] for lat, lng in thinned]
