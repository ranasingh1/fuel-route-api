from django.test import SimpleTestCase

from fuelroute.services.routing import build_route
from fuelroute.services.stations import Station, stations_along_route


def make_station(i, lat, lng, price=3.5):
    return Station(id=i, opis_id=str(i), name=f"Stop {i}", address="", city="X",
                   state="TX", price=price, lat=lat, lng=lng)


class StationsAlongRouteTests(SimpleTestCase):
    def setUp(self):
        points = [(30.0 + k * 0.1, -97.0) for k in range(101)]
        self.route = build_route(points, distance_miles=690.0, duration_seconds=36000)

    def test_keeps_close_stations_and_drops_far_ones(self):
        near = make_station(1, 32.0, -97.05)  # ~3 mi off the line
        far = make_station(2, 32.0, -97.6)    # ~35 mi off the line
        matches = stations_along_route(self.route, max_distance_miles=10, stations=(near, far))
        self.assertEqual([m.station.id for m in matches], [1])
        self.assertLess(matches[0].off_route_miles, 4)

    def test_route_mile_is_position_along_route(self):
        s = make_station(1, 35.0, -97.0)  # halfway up the line
        [m] = stations_along_route(self.route, max_distance_miles=10, stations=(s,))
        self.assertAlmostEqual(m.route_mile, 345, delta=2)

    def test_results_sorted_by_route_mile(self):
        stations = (make_station(1, 38.0, -97.0), make_station(2, 31.0, -97.0), make_station(3, 34.0, -97.0))
        matches = stations_along_route(self.route, max_distance_miles=10, stations=stations)
        self.assertEqual([m.station.id for m in matches], [2, 3, 1])

    def test_stations_outside_bounding_box_skipped(self):
        stations = (make_station(1, 45.0, -80.0),)
        self.assertEqual(stations_along_route(self.route, max_distance_miles=10, stations=stations), [])
