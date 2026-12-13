from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from fuelroute.models import FuelStation, Place
from fuelroute.services.stations import clear_station_cache


def encode_polyline(points, precision=6):
    factor = 10 ** precision
    out, prev_lat, prev_lng = [], 0, 0
    for lat, lng in points:
        ilat, ilng = round(lat * factor), round(lng * factor)
        for delta in (ilat - prev_lat, ilng - prev_lng):
            value = ~(delta << 1) if delta < 0 else delta << 1
            while value >= 0x20:
                out.append(chr((0x20 | (value & 0x1F)) + 63))
                value >>= 5
            out.append(chr(value + 63))
        prev_lat, prev_lng = ilat, ilng
    return "".join(out)


def osrm_response(points, distance_m, duration_s=40000):
    return mock.Mock(json=lambda: {
        "code": "Ok",
        "routes": [{"distance": distance_m, "duration": duration_s, "geometry": encode_polyline(points)}],
    })


# straight line north along lng -97, ~967 mi
ROUTE_POINTS = [(30.0 + k * 0.05, -97.0) for k in range(281)]
ROUTE_METERS = 967 * 1609.344


@override_settings(FUEL_ROUTE={
    "VEHICLE_RANGE_MILES": 500, "VEHICLE_MPG": 10, "MAX_STATION_DISTANCE_MILES": 10,
    "MIN_SAVING_PER_GALLON": 0.0,
    "OSRM_BASE_URL": "http://osrm.test", "NOMINATIM_BASE_URL": "http://nominatim.test",
    "HTTP_USER_AGENT": "test", "HTTP_TIMEOUT_SECONDS": 5, "ROUTE_CACHE_SECONDS": 60,
})
class RouteApiTests(TestCase):
    def setUp(self):
        cache.clear()
        clear_station_cache()
        Place.objects.create(name="Southtown", name_key="southtown", state="TX", lat=30.0, lng=-97.0)
        Place.objects.create(name="Northtown", name_key="northtown", state="NE", lat=44.0, lng=-97.0)
        # mile ~ (lat - 30) * 69
        for opis, lat, price in [("1", 33.0, 3.80), ("2", 36.5, 3.10), ("3", 37.0, 3.90), ("4", 40.0, 3.40)]:
            FuelStation.objects.create(opis_id=opis, name=f"Stop {opis}", address="I-35", city="X",
                                       state="TX", price=price, lat=lat, lng=-97.02)
        FuelStation.objects.create(opis_id="far", name="Far Away", address="", city="Y", state="TX",
                                   price=1.00, lat=36.0, lng=-99.0)

    def tearDown(self):
        clear_station_cache()

    @mock.patch("fuelroute.services.routing.requests.get")
    def test_happy_path(self, http_get):
        http_get.return_value = osrm_response(ROUTE_POINTS, ROUTE_METERS)
        resp = self.client.get(reverse("route"), {"start": "Southtown, TX", "finish": "Northtown, NE"})
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()

        self.assertAlmostEqual(body["route"]["distance_miles"], 967, delta=1)
        names = [s["name"] for s in body["fuel_stops"]]
        self.assertEqual(names, ["Stop 2", "Stop 4"])
        self.assertNotIn("Far Away", names)
        self.assertGreater(body["summary"]["total_fuel_cost_usd"], 0)
        self.assertEqual(body["meta"]["routing_api_calls"], 1)
        self.assertEqual(body["meta"]["geocoding_api_calls"], 0)
        self.assertEqual(body["route"]["geometry"]["type"], "LineString")
        self.assertIn("/api/route/map/?", body["map_url"])
        http_get.assert_called_once()

    @mock.patch("fuelroute.services.routing.requests.get")
    def test_second_request_uses_cache(self, http_get):
        http_get.return_value = osrm_response(ROUTE_POINTS, ROUTE_METERS)
        params = {"start": "Southtown, TX", "finish": "Northtown, NE"}
        self.client.get(reverse("route"), params)
        body = self.client.get(reverse("route"), params).json()
        self.assertEqual(body["meta"]["routing_api_calls"], 0)
        self.assertTrue(body["meta"]["route_from_cache"])
        http_get.assert_called_once()

    @mock.patch("fuelroute.services.routing.requests.get")
    def test_post_json(self, http_get):
        http_get.return_value = osrm_response(ROUTE_POINTS, ROUTE_METERS)
        resp = self.client.post(reverse("route"), {"start": "30.0,-97.0", "finish": "44.0,-97.0"},
                                content_type="application/json")
        self.assertEqual(resp.status_code, 200)

    def test_missing_params(self):
        resp = self.client.get(reverse("route"), {"start": "Southtown, TX"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("finish", resp.json()["error"]["fields"])

    def test_outside_usa(self):
        resp = self.client.get(reverse("route"), {"start": "51.5,-0.12", "finish": "Northtown, NE"})
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()["error"]["code"], "location_outside_usa")

    @mock.patch("fuelroute.services.routing.requests.get")
    def test_gap_without_stations(self, http_get):
        FuelStation.objects.filter(opis_id__in=["1", "2", "3"]).delete()
        clear_station_cache()
        http_get.return_value = osrm_response(ROUTE_POINTS, ROUTE_METERS)
        resp = self.client.get(reverse("route"), {"start": "Southtown, TX", "finish": "Northtown, NE"})
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()["error"]["code"], "no_fuel_plan")

    @mock.patch("fuelroute.services.routing.requests.get")
    def test_routing_down(self, http_get):
        import requests
        http_get.side_effect = requests.ConnectionError("boom")
        resp = self.client.get(reverse("route"), {"start": "Southtown, TX", "finish": "Northtown, NE"})
        self.assertEqual(resp.status_code, 502)

    @mock.patch("fuelroute.services.routing.requests.get")
    def test_map_page(self, http_get):
        http_get.return_value = osrm_response(ROUTE_POINTS, ROUTE_METERS)
        resp = self.client.get(reverse("route-map"), {"start": "Southtown, TX", "finish": "Northtown, NE"})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Stop 2")
        self.assertContains(resp, "leaflet")

    @mock.patch("fuelroute.services.routing.requests.get")
    def test_min_saving_param(self, http_get):
        http_get.return_value = osrm_response(ROUTE_POINTS, ROUTE_METERS)
        ok = self.client.get(reverse("route"), {"start": "Southtown, TX", "finish": "Northtown, NE", "min_saving": "0.1"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["min_saving_per_gallon"], 0.1)
        self.assertIn("min_saving=0.1", ok.json()["map_url"])
        bad = self.client.get(reverse("route"), {"start": "Southtown, TX", "finish": "Northtown, NE", "min_saving": "-1"})
        self.assertEqual(bad.status_code, 400)
