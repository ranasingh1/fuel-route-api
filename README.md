# Spotter Fuel Route API

Django API that takes a start and finish location in the USA and returns:

- the driving route (GeoJSON line plus a link to a rendered map),
- the fuel stops to make along the way, picked for the lowest total cost,
- the total money spent on fuel.

The vehicle has a 500 mile range and gets 10 mpg (configurable).

**One external call per request:** a single routing request to OSRM. Start and finish given as
`City, ST` or `lat,lng` are resolved locally. Repeat routes are cached, so they make no external call at all.

---

## Quick start

Requires Python 3.12+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py load_fuel_data      # ~6.6k stations + US place table, takes a few seconds
python manage.py runserver
```

```bash
curl "http://127.0.0.1:8000/api/route/?start=Chicago,%20IL&finish=Dallas,%20TX"
```

Open the map in a browser:
<http://127.0.0.1:8000/api/route/map/?start=Chicago,%20IL&finish=Dallas,%20TX>

Run the tests:

```bash
python manage.py test
```

A Postman collection is in `postman_collection.json`.

---

## API

### `GET /api/route/?start=...&finish=...`
### `POST /api/route/` with `{"start": "...", "finish": "..."}`

| Param        | Required | Notes |
|--------------|----------|-------|
| `start`      | yes      | see formats below |
| `finish`     | yes      | see formats below |
| `min_saving` | no       | $/gal a station must save before it's worth an extra stop (default `0.10`; `0` = strictly cheapest plan) |

`start` / `finish` accept:

| Input                     | Example                     | Resolved by                      |
|---------------------------|-----------------------------|----------------------------------|
| City and state            | `Chicago, IL`, `dallas tx`  | local US Census place table      |
| Coordinates               | `41.8781,-87.6298`          | parsed, checked against US border |
| Any other address         | `1600 Pennsylvania Ave, Washington, DC` | Nominatim (cached)  |

### Live example: Chicago, IL to Dallas, TX

```bash
curl "http://127.0.0.1:8000/api/route/?start=Chicago,%20IL&finish=Dallas,%20TX"
```

Result from a real run (prices from the provided file, route from OSRM):

```json
{
  "start":  {"query": "Chicago, IL", "label": "Chicago, IL", "lat": 41.8375, "lng": -87.6866, "resolved_by": "local"},
  "finish": {"query": "Dallas, TX",  "label": "Dallas, TX",  "lat": 32.7936, "lng": -96.7667, "resolved_by": "local"},
  "route": {
    "distance_miles": 961.5,
    "duration_hours": 17.08,
    "geometry": {"type": "LineString", "coordinates": [[-87.68661, 41.83751], "... 1,600 points ..."]}
  },
  "fuel_stops": [
    {
      "stop": 1, "name": "SHELL", "address": "I-55, EXIT 48", "city": "Osceola", "state": "AR",
      "lat": 35.690217, "lng": -89.988295, "price_per_gallon": 2.999, "mile_marker": 477.4,
      "distance_from_route_miles": 3.3, "fuel_on_arrival_gallons": 2.26,
      "gallons_purchased": 28.88, "cost_usd": 86.61
    },
    {
      "stop": 2, "name": "Quiktrip #7900", "address": "I-30 & FM-989", "city": "Texarkana", "state": "TX",
      "lat": 33.449204, "lng": -94.085008, "price_per_gallon": 2.857, "mile_marker": 788.8,
      "distance_from_route_miles": 0.5, "fuel_on_arrival_gallons": 0.0,
      "gallons_purchased": 17.27, "cost_usd": 49.34
    }
  ],
  "summary": {
    "total_fuel_cost_usd": 135.95,
    "gallons_purchased": 46.15,
    "gallons_used_for_trip": 96.15,
    "number_of_stops": 2,
    "average_price_paid": 2.946,
    "stations_considered": 189
  },
  "min_saving_per_gallon": 0.1,
  "vehicle": {"range_miles": 500.0, "mpg": 10.0, "tank_gallons": 50.0},
  "map_url": "http://127.0.0.1:8000/api/route/map/?start=Chicago%2C+IL&finish=Dallas%2C+TX",
  "meta": {"routing_api_calls": 1, "geocoding_api_calls": 0, "route_from_cache": false, "elapsed_ms": 1089.3}
}
```

- **Fuel.** The truck starts with 50 gal, uses 96.15 gal over 961.5 mi, and buys the other 46.15 gal at two stops.
- **Speed.** The first call takes about 1 s, almost all of it waiting on the public OSRM server; local work is under 100 ms.
  The same request again is served from cache in about 12 ms, with 0 external calls.
- **Strictly cheapest.** `min_saving=0` gives the strictly cheapest plan: $133.24 with 4 stops,
  two of them for under 5 gal. The default 10¢ threshold trades about 2% for half the stops.

Other runs: New York to Los Angeles is 2,810 mi, 8 stops, $705.05. Seattle to Miami is 3,325 mi, 10 stops, $847.08.

### Errors

All errors look like `{"error": {"code": "...", "message": "..."}}`.

| Status | Code                   | When                                         |
|--------|------------------------|----------------------------------------------|
| 400    | `invalid_input`        | `start` or `finish` missing                  |
| 422    | `location_not_found`   | the location can't be geocoded               |
| 422    | `location_outside_usa` | coordinates outside the USA                  |
| 422    | `no_route`             | no drivable route (e.g. to Hawaii)           |
| 422    | `no_fuel_plan`         | a stretch longer than 500 mi has no station  |
| 502    | `routing_failed`       | the routing service is down                  |

---

## How it works

```
request ──► resolve start/finish ──► OSRM route (1 call, cached) ──► stations near route ──► fuel plan
              local table / lat,lng       full polyline                 grid index, ~30 ms     greedy, O(n)
```

1. **Geocoding** (`services/geocoding.py`). `City, ST` is looked up in a table of
   ~32k US places loaded from the Census Gazetteer, so the common case needs no API call.
   Coordinates are checked against the Census US outline (`services/border.py`).
   Anything else goes to Nominatim, limited to the US and cached.
2. **Routing** (`services/routing.py`). One request to the public OSRM server returns the
   full route geometry, as an encoded polyline that is about 5x smaller than GeoJSON, and the distance. Cumulative mileage is computed along the polyline and
   scaled to OSRM's distance, so every point has a mile marker. The route is cached by its
   endpoints.
3. **Stations on the route** (`services/stations.py`). All stations are held in memory
   (loaded once per process). The route is sampled about every mile into a lat/lng grid, and each
   station inside the route's bounding box is checked against its neighbouring grid cells.
   Stations within `MAX_STATION_DISTANCE_MILES` (default 10) of the route get a mile marker.
4. **Fuel plan** (`services/optimizer.py`). This is the classic fixed-route refuelling greedy:
   - if a cheaper station is within one tank, buy just enough to reach it;
   - otherwise, if the destination is within one tank, buy just enough to finish;
   - otherwise fill up and go to the cheapest station within range.

   With `min_saving=0` this is the cheapest possible plan, O(n) over the stations on the route.
   On long trips, though, prices drift by a cent or two from exit to exit, and the cheapest plan
   picks up many small top-ups. So by default a station only counts as "cheaper" if it saves at
   least 10¢/gal, and near-ties go to the furthest station:

   | Route   | Strictly cheapest | Default (10¢)         |
   |---------|-------------------|-----------------------|
   | CHI-DAL | 4 stops, $133.24  | 2 stops, $135.97      |
   | NY-LA   | 15 stops, $698.61 | 8 stops, $705.03      |
   | SEA-MIA | 17 stops, $838.58 | 10 stops, $847.08     |

   The vehicle starts with a full tank. The optimizer is pure Python with no Django imports,
   and it is unit tested on its own.

### Station data

The price file has city/state but no coordinates, so `scripts/build_station_coords.py` places
each stop at its city's centre point:

- **Census first.** The US Census Gazetteer places ~95% of stops. The rest go to Nominatim, and a hit is only
  accepted if it lands near a town in the right state. Results are cached in `data/nominatim_lookups.json`.
- **Coverage.** 6,618 of 6,626 US stops are placed.
- Duplicate OPIS ids are merged, keeping the lowest price.
- Canadian rows are dropped, since routes are US-only.

The output (`data/fuel_stations.csv`, `data/us_places.csv`, `data/us_border.json`) is committed,
so setup is offline and the API never geocodes stations at request time.

### Assumptions and trade-offs

- **Starting tank.** The vehicle starts full. The reported cost is the fuel bought along the way.
- **Station position.** Stations sit at their city's centre point, so the 10 mile corridor allows for that.
  Detour distance to a station is not charged.
- **Public servers.** The OSRM and Nominatim servers are the free public demos. For production, point
  `OSRM_BASE_URL` / `NOMINATIM_BASE_URL` at self-hosted instances.
- **Cache.** The cache is in-process (`LocMemCache`). Use Redis when running several workers.

## Configuration

All settings are read from environment variables (see `.env.example`):

`VEHICLE_RANGE_MILES`, `VEHICLE_MPG`, `MAX_STATION_DISTANCE_MILES`, `MIN_SAVING_PER_GALLON`, `OSRM_BASE_URL`,
`NOMINATIM_BASE_URL`, `ROUTE_CACHE_SECONDS`, `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`.

## Project layout

```
config/                     Django settings and root urls
fuelroute/
  views.py                  API view + map page
  serializers.py            request validation
  models.py                 FuelStation, Place
  services/
    geocoding.py            input -> coordinates
    border.py               point-in-USA check
    routing.py              OSRM client, mile markers
    stations.py             stations along the route
    optimizer.py            cheapest refuelling plan
    planner.py              ties it together, caching, response shape
  management/commands/load_fuel_data.py
  templates/fuelroute/map.html
  tests/
scripts/                    one-off data prep
data/                       price file + prepared data
```
