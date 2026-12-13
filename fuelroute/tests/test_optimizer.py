from django.test import SimpleTestCase

from fuelroute.services.optimizer import NoFeasiblePlan, StationOnRoute, plan_fuel_stops

RANGE, MPG = 500.0, 10.0


def st(mile, price, name=None):
    return StationOnRoute(mile=mile, price=price, ref=name or f"s{mile}")


class PlanFuelStopsTests(SimpleTestCase):
    def test_short_trip_needs_no_fuel(self):
        plan = plan_fuel_stops([st(100, 3.0)], total_miles=450, range_miles=RANGE, mpg=MPG)
        self.assertEqual(plan.purchases, [])
        self.assertEqual(plan.total_cost, 0)
        self.assertAlmostEqual(plan.gallons_used, 45)

    def test_buys_only_what_is_needed_to_finish(self):
        plan = plan_fuel_stops([st(400, 4.0)], total_miles=700, range_miles=RANGE, mpg=MPG)
        self.assertEqual(len(plan.purchases), 1)
        p = plan.purchases[0]
        self.assertAlmostEqual(p.fuel_on_arrival, 10)
        self.assertAlmostEqual(p.gallons, 20)  # needs 30 gal for the last 300 mi
        self.assertAlmostEqual(plan.total_cost, 80)

    def test_picks_cheapest_station_in_range(self):
        stations = [st(300, 4.00, "pricey"), st(450, 3.00, "cheap")]
        plan = plan_fuel_stops(stations, total_miles=800, range_miles=RANGE, mpg=MPG)
        self.assertEqual([p.station.ref for p in plan.purchases], ["cheap"])
        self.assertAlmostEqual(plan.purchases[0].gallons, 30)
        self.assertAlmostEqual(plan.total_cost, 90)

    def test_buys_just_enough_to_reach_cheaper_station(self):
        stations = [st(480, 5.00, "pricey"), st(700, 2.00, "cheap")]
        plan = plan_fuel_stops(stations, total_miles=1100, range_miles=RANGE, mpg=MPG)
        refs = [(p.station.ref, round(p.gallons, 2)) for p in plan.purchases]
        # 2 gal left at 480, needs 22 to reach 700
        self.assertEqual(refs, [("pricey", 20.0), ("cheap", 40.0)])
        self.assertAlmostEqual(plan.total_cost, 20 * 5 + 40 * 2)

    def test_fills_up_when_current_station_is_cheapest(self):
        stations = [st(400, 2.00, "cheap"), st(850, 4.00, "pricey")]
        plan = plan_fuel_stops(stations, total_miles=1200, range_miles=RANGE, mpg=MPG)
        first = plan.purchases[0]
        self.assertEqual(first.station.ref, "cheap")
        self.assertAlmostEqual(first.fuel_on_arrival + first.gallons, 50)

    def test_multiple_stops_on_long_trip(self):
        stations = [st(m, 3.5) for m in range(100, 2000, 100)]
        plan = plan_fuel_stops(stations, total_miles=2000, range_miles=RANGE, mpg=MPG)
        self.assertGreaterEqual(len(plan.purchases), 3)
        self.assertAlmostEqual(plan.gallons_purchased, 200 - 50)
        self.assertAlmostEqual(plan.total_cost, 150 * 3.5)

    def test_never_runs_dry(self):
        stations = [st(120, 3.9), st(380, 3.1), st(610, 4.4), st(900, 2.9), st(1150, 3.6), st(1400, 3.3)]
        plan = plan_fuel_stops(stations, total_miles=1700, range_miles=RANGE, mpg=MPG)
        fuel, pos = 50.0, 0.0
        for p in plan.purchases:
            fuel -= (p.station.mile - pos) / MPG
            self.assertGreaterEqual(fuel, -1e-6)
            self.assertAlmostEqual(fuel, p.fuel_on_arrival, places=6)
            fuel += p.gallons
            self.assertLessEqual(fuel, 50 + 1e-6)
            pos = p.station.mile
        fuel -= (1700 - pos) / MPG
        self.assertAlmostEqual(fuel, 0.0, places=6)

    def test_gap_longer_than_range_is_reported(self):
        with self.assertRaises(NoFeasiblePlan) as ctx:
            plan_fuel_stops([st(200, 3.0), st(800, 3.0)], total_miles=1000, range_miles=RANGE, mpg=MPG)
        self.assertAlmostEqual(ctx.exception.from_mile, 200)

    def test_ignores_stations_beyond_destination(self):
        plan = plan_fuel_stops([st(450, 3.0), st(900, 1.0)], total_miles=600, range_miles=RANGE, mpg=MPG)
        self.assertEqual([p.station.ref for p in plan.purchases], ["s450"])

    def test_min_saving_skips_marginal_stops(self):
        stations = [st(400, 3.00, "a"), st(480, 2.98, "b"), st(900, 3.50, "c")]
        strict = plan_fuel_stops(stations, total_miles=1000, range_miles=RANGE, mpg=MPG)
        relaxed = plan_fuel_stops(stations, total_miles=1000, range_miles=RANGE, mpg=MPG,
                                  min_saving_per_gallon=0.05)
        self.assertEqual([p.station.ref for p in strict.purchases], ["b", "c"])
        self.assertEqual([p.station.ref for p in relaxed.purchases][0], "b")
        self.assertLessEqual(len(relaxed.purchases), len(strict.purchases))
        self.assertGreaterEqual(relaxed.total_cost, strict.total_cost - 1e-9)
