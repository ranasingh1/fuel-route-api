from unittest import mock

from django.core.cache import cache
from django.test import TestCase

from fuelroute.models import Place
from fuelroute.services.exceptions import LocationNotFound, LocationOutsideUSA
from fuelroute.services.geo import place_key
from fuelroute.services.geocoding import resolve_location


class ResolveLocationTests(TestCase):
    def setUp(self):
        cache.clear()
        Place.objects.create(name="Chicago", name_key="chicago", state="IL", lat=41.8375, lng=-87.6866)
        Place.objects.create(name="St. Louis", name_key=place_key("St. Louis"), state="MO", lat=38.6358, lng=-90.2451)

    def test_coordinates(self):
        loc = resolve_location("41.88, -87.63")
        self.assertEqual((loc.lat, loc.lng, loc.source), (41.88, -87.63, "coordinates"))

    def test_coordinates_outside_usa(self):
        with self.assertRaises(LocationOutsideUSA):
            resolve_location("51.5, -0.12")  # London

    @mock.patch("fuelroute.services.geocoding.requests.get")
    def test_city_state_resolved_locally(self, http_get):
        for text in ("Chicago, IL", "chicago il", "Chicago, IL, USA"):
            loc = resolve_location(text)
            self.assertEqual(loc.source, "local")
            self.assertEqual(loc.label, "Chicago, IL")
        loc = resolve_location("Saint Louis, MO")
        self.assertEqual(loc.label, "St. Louis, MO")
        http_get.assert_not_called()

    @mock.patch("fuelroute.services.geocoding.requests.get")
    def test_falls_back_to_nominatim_and_caches(self, http_get):
        http_get.return_value = mock.Mock(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: [{"lat": "32.7767", "lon": "-96.7970", "display_name": "Dallas, Texas, USA"}],
        )
        loc = resolve_location("1500 Marilla St, Dallas, TX")
        self.assertEqual(loc.source, "nominatim")
        self.assertAlmostEqual(loc.lat, 32.7767)
        resolve_location("1500 Marilla St, Dallas, TX")
        self.assertEqual(http_get.call_count, 1)

    @mock.patch("fuelroute.services.geocoding.requests.get")
    def test_unknown_place(self, http_get):
        http_get.return_value = mock.Mock(status_code=200, raise_for_status=lambda: None, json=lambda: [])
        with self.assertRaises(LocationNotFound):
            resolve_location("Nowhereville Zz 00000")

    def test_empty(self):
        with self.assertRaises(LocationNotFound):
            resolve_location("   ")


class BorderTests(TestCase):
    def test_inside(self):
        from fuelroute.services.border import inside_usa
        for lat, lng in [(41.88, -87.63), (32.78, -96.80), (39.74, -104.99), (61.22, -149.90), (21.31, -157.86)]:
            self.assertTrue(inside_usa(lat, lng), (lat, lng))

    def test_outside(self):
        from fuelroute.services.border import inside_usa
        for lat, lng in [(43.65, -79.38), (19.43, -99.13), (45.50, -73.57), (49.28, -123.12), (51.5, -0.12)]:
            self.assertFalse(inside_usa(lat, lng), (lat, lng))

    def test_toronto_coordinates_rejected(self):
        with self.assertRaises(LocationOutsideUSA):
            resolve_location("43.6532,-79.3832")

    def test_invalid_coordinates(self):
        with self.assertRaises(LocationNotFound):
            resolve_location("123.0,-500.0")
