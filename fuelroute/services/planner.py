import hashlib
import logging
import time

from django.conf import settings
from django.core.cache import cache

from fuelroute.services.exceptions import NoFuelPlan
from fuelroute.services.geocoding import Location, resolve_location
from fuelroute.services.optimizer import NoFeasiblePlan, StationOnRoute, plan_fuel_stops
from fuelroute.services.routing import Route, fetch_route, simplify_for_output
from fuelroute.services.stations import stations_along_route

log = logging.getLogger(__name__)


def _route_cache_key(start: Location, finish: Location) -> str:
    raw = f"{start.lat:.4f},{start.lng:.4f}|{finish.lat:.4f},{finish.lng:.4f}"
    return "route:" + hashlib.sha1(raw.encode()).hexdigest()


def _get_route(start: Location, finish: Location) -> tuple[Route, bool]:
    key = _route_cache_key(start, finish)
    route = cache.get(key)
    if route is not None:
        return route, True
    route = fetch_route(start.lat, start.lng, finish.lat, finish.lng)
    cache.set(key, route, timeout=settings.FUEL_ROUTE["ROUTE_CACHE_SECONDS"])
    return route, False


def _location_payload(loc: Location) -> dict:
    return {"query": loc.query, "label": loc.label, "lat": loc.lat, "lng": loc.lng, "resolved_by": loc.source}


def plan_trip(start_query: str, finish_query: str, min_saving: float | None = None) -> dict:
    cfg = settings.FUEL_ROUTE
    if min_saving is None:
        min_saving = cfg.get("MIN_SAVING_PER_GALLON", 0.0)
    t0 = time.perf_counter()

    start = resolve_location(start_query)
    finish = resolve_location(finish_query)
    route, route_cached = _get_route(start, finish)

    matches = stations_along_route(route, cfg["MAX_STATION_DISTANCE_MILES"])
    candidates = [StationOnRoute(mile=m.route_mile, price=m.station.price, ref=m) for m in matches]

    try:
        plan = plan_fuel_stops(
            candidates,
            total_miles=route.distance_miles,
            range_miles=cfg["VEHICLE_RANGE_MILES"],
            mpg=cfg["VEHICLE_MPG"],
            min_saving_per_gallon=min_saving,
        )
    except NoFeasiblePlan as exc:
        raise NoFuelPlan(str(exc)) from exc

    stops = []
    for n, p in enumerate(plan.purchases, start=1):
        m = p.station.ref
        st = m.station
        stops.append({
            "stop": n,
            "name": st.name,
            "address": st.address,
            "city": st.city,
            "state": st.state,
            "lat": st.lat,
            "lng": st.lng,
            "price_per_gallon": round(st.price, 3),
            "mile_marker": round(m.route_mile, 1),
            "distance_from_route_miles": round(m.off_route_miles, 1),
            "fuel_on_arrival_gallons": round(p.fuel_on_arrival, 2),
            "gallons_purchased": round(p.gallons, 2),
            "cost_usd": round(p.cost, 2),
        })

    geocoding_calls = sum(1 for loc in (start, finish) if loc.source == "nominatim")
    elapsed_ms = (time.perf_counter() - t0) * 1000
    log.info("planned %s -> %s: %.0f mi, %d stops, %.0f ms",
             start.label, finish.label, route.distance_miles, len(stops), elapsed_ms)

    return {
        "start": _location_payload(start),
        "finish": _location_payload(finish),
        "route": {
            "distance_miles": round(route.distance_miles, 1),
            "duration_hours": round(route.duration_seconds / 3600, 2),
            "geometry": {"type": "LineString", "coordinates": simplify_for_output(route)},
        },
        "fuel_stops": stops,
        "summary": {
            "total_fuel_cost_usd": round(plan.total_cost, 2),
            "gallons_purchased": round(plan.gallons_purchased, 2),
            "gallons_used_for_trip": round(plan.gallons_used, 2),
            "number_of_stops": len(stops),
            "average_price_paid": round(plan.total_cost / plan.gallons_purchased, 3) if plan.gallons_purchased else None,
            "stations_considered": len(matches),
        },
        "min_saving_per_gallon": min_saving,
        "vehicle": {
            "range_miles": cfg["VEHICLE_RANGE_MILES"],
            "mpg": cfg["VEHICLE_MPG"],
            "tank_gallons": round(cfg["VEHICLE_RANGE_MILES"] / cfg["VEHICLE_MPG"], 1),
        },
        "assumptions": [
            "Vehicle starts with a full tank; cost covers fuel bought along the route.",
            "Stations within "
            f"{cfg['MAX_STATION_DISTANCE_MILES']:g} miles of the route are eligible; detour distance is not charged.",
            "Station positions are their city's centre point (the price file has no coordinates).",
            f"An extra stop is only added when it saves at least ${min_saving:.2f}/gal "
            "(pass min_saving=0 for the strictly cheapest plan).",
        ],
        "meta": {
            "routing_api_calls": 0 if route_cached else 1,
            "geocoding_api_calls": geocoding_calls,
            "route_from_cache": route_cached,
            "elapsed_ms": round(elapsed_ms, 1),
        },
    }
