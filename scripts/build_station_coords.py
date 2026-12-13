"""
Adds coordinates to the fuel price CSV (city centre from the Census Gazetteer,
Nominatim for the few it can't match). Run once; the output is committed.

    python scripts/build_station_coords.py \
        --prices data/fuel-prices-for-be-assessment.csv \
        --gazetteer /path/to/2024_Gaz_place_national.txt
"""

import argparse
import csv
import json
import re
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fuelroute.services.geo import haversine_miles, place_key  # noqa: E402

STATIONS_OUT = ROOT / "data" / "fuel_stations.csv"
PLACES_OUT = ROOT / "data" / "us_places.csv"
LOOKUP_CACHE = ROOT / "data" / "nominatim_lookups.json"

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "spotter-fuel-route/1.0"

# 50 states + DC; the file also has some Canadian stops
US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID",
    "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO",
    "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA",
    "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
}

# Gazetteer names end in "city", "town" etc.
SUFFIX_RE = re.compile(
    r"\s+(city|town|village|borough|CDP|municipality|urban county|"
    r"city and borough|consolidated government|metropolitan government|"
    r"unified government|corporation|plantation|comunidad|zona urbana)"
    r"(\s*\(.*\))?$",
    re.IGNORECASE,
)


# e.g. "Augusta-Richmond County consolidated government (balance)" -> "Augusta"
CONSOLIDATED_RE = re.compile(r"\(balance\)|consolidated|metropolitan government|unified government", re.IGNORECASE)


def load_gazetteer(path: Path) -> dict[tuple[str, str], tuple[float, float, str]]:
    places: dict[tuple[str, str], tuple[float, float, str]] = {}
    with path.open(encoding="utf-8") as fh:
        reader = csv.reader(fh, delimiter="\t")
        next(reader)
        for row in reader:
            state, raw_name = row[0].strip(), row[3].strip()
            lat, lng = float(row[10]), float(row[11].strip())
            clean = SUFFIX_RE.sub("", raw_name)
            key = (place_key(clean), state)
            # prefer incorporated places over CDPs
            if key not in places or not raw_name.endswith("CDP"):
                places[key] = (lat, lng, clean)
            if CONSOLIDATED_RE.search(raw_name) and "-" in clean:
                short = clean.split("-")[0].strip()
                places.setdefault((place_key(short), state), (lat, lng, short))
    return places


def _nominatim(params: dict) -> list[list[float]]:
    params = {**params, "format": "json", "limit": 5, "countrycodes": "us"}
    resp = requests.get(NOMINATIM_URL, params=params, headers={"User-Agent": USER_AGENT}, timeout=15)
    resp.raise_for_status()
    time.sleep(1.1)  # Nominatim allows 1 req/s
    return [[float(h["lat"]), float(h["lon"])] for h in resp.json()]


def nominatim_lookup(city: str, state: str, state_points: list[tuple[float, float]]) -> list[float] | None:
    def in_state(lat: float, lng: float) -> bool:
        return any(haversine_miles(lat, lng, a, b) <= 30 for a, b in state_points)

    for params in ({"city": city, "state": state}, {"q": f"{city}, {state}"}):
        for lat, lng in _nominatim(params):
            if in_state(lat, lng):
                return [lat, lng]
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prices", type=Path, required=True)
    parser.add_argument("--gazetteer", type=Path, required=True)
    parser.add_argument("--skip-nominatim", action="store_true")
    args = parser.parse_args()

    places = load_gazetteer(args.gazetteer)
    # "La Place" vs "LaPlace"
    compact = {(k.replace(" ", ""), st): v for (k, st), v in places.items()}
    points_by_state: dict[str, list[tuple[float, float]]] = {}
    for (_, st), (lat, lng, _) in places.items():
        points_by_state.setdefault(st, []).append((lat, lng))

    with args.prices.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))

    # some OPIS ids repeat; keep the cheapest
    stations: dict[str, dict] = {}
    skipped_non_us = 0
    for row in rows:
        if row["State"].strip() not in US_STATES:
            skipped_non_us += 1
            continue
        sid = row["OPIS Truckstop ID"].strip()
        price = float(row["Retail Price"])
        if sid not in stations or price < float(stations[sid]["Retail Price"]):
            stations[sid] = row

    saved = json.loads(LOOKUP_CACHE.read_text()) if LOOKUP_CACHE.exists() else {}
    fallback_cache: dict[str, list[float] | None] = saved
    new_lookups = 0
    out_rows = []
    unmatched = 0
    for sid, row in stations.items():
        city, state = row["City"].strip(), row["State"].strip()
        key_name = place_key(city)
        hit = places.get((key_name, state)) or compact.get((key_name.replace(" ", ""), state))
        source = "gazetteer"
        coords = (hit[0], hit[1]) if hit else None

        if coords is None and not args.skip_nominatim:
            key = f"{city}|{state}"
            if key not in fallback_cache:
                fallback_cache[key] = nominatim_lookup(city, state, points_by_state.get(state, []))
                new_lookups += 1
            coords = fallback_cache[key]
            source = "nominatim"

        if coords is None:
            unmatched += 1
            continue

        out_rows.append({
            "opis_id": sid,
            "name": row["Truckstop Name"].strip(),
            "address": row["Address"].strip(),
            "city": city,
            "state": state,
            "price": round(float(row["Retail Price"]), 4),
            "lat": round(coords[0], 6),
            "lng": round(coords[1], 6),
            "geo_source": source,
        })

    LOOKUP_CACHE.write_text(json.dumps(fallback_cache, indent=1, sort_keys=True))

    with STATIONS_OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(out_rows[0].keys()))
        writer.writeheader()
        writer.writerows(out_rows)

    with PLACES_OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["name", "state", "lat", "lng"])
        for (_, state), (lat, lng, name) in sorted(places.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            writer.writerow([name, state, round(lat, 5), round(lng, 5)])

    print(f"stations in file: {len(rows)}  non-US rows skipped: {skipped_non_us}  unique US: {len(stations)}  "
          f"geocoded: {len(out_rows)}  unmatched: {unmatched}  "
          f"nominatim lookups: {new_lookups} new, {len(fallback_cache)} cached")
    return 0


if __name__ == "__main__":
    sys.exit(main())
