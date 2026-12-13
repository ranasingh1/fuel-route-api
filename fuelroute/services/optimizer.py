from dataclasses import dataclass, field
from typing import Any, Sequence

EPS = 1e-9


class NoFeasiblePlan(Exception):
    def __init__(self, from_mile: float, gap_miles: float):
        self.from_mile = from_mile
        self.gap_miles = gap_miles
        super().__init__(
            f"No fuel station within range after mile {from_mile:.0f} "
            f"(next gap is {gap_miles:.0f} miles)."
        )


@dataclass(frozen=True)
class StationOnRoute:
    mile: float
    price: float
    ref: Any = None


@dataclass
class Purchase:
    station: StationOnRoute
    gallons: float
    cost: float
    fuel_on_arrival: float


@dataclass
class FuelPlan:
    purchases: list[Purchase] = field(default_factory=list)
    total_miles: float = 0.0
    mpg: float = 0.0

    @property
    def total_cost(self) -> float:
        return sum(p.cost for p in self.purchases)

    @property
    def gallons_purchased(self) -> float:
        return sum(p.gallons for p in self.purchases)

    @property
    def gallons_used(self) -> float:
        return self.total_miles / self.mpg if self.mpg else 0.0


def plan_fuel_stops(
    stations: Sequence[StationOnRoute],
    total_miles: float,
    range_miles: float,
    mpg: float,
    min_saving_per_gallon: float = 0.0,
) -> FuelPlan:
    if range_miles <= 0 or mpg <= 0:
        raise ValueError("range_miles and mpg must be positive")

    capacity = range_miles / mpg
    route = sorted((s for s in stations if 0 <= s.mile < total_miles), key=lambda s: s.mile)
    plan = FuelPlan(total_miles=total_miles, mpg=mpg)

    pos = 0.0
    price_here = 0.0  # the starting tank is already paid for
    here: StationOnRoute | None = None
    fuel = capacity
    i = 0

    while True:
        while i < len(route) and route[i].mile <= pos + EPS:
            i += 1

        reach = pos + range_miles
        in_range = []
        j = i
        while j < len(route) and route[j].mile <= reach + EPS:
            in_range.append(route[j])
            j += 1

        cheaper = next((s for s in in_range if s.price < price_here - min_saving_per_gallon - EPS), None)

        if cheaper is not None:
            target, target_mile = cheaper, cheaper.mile
            needed = (target_mile - pos) / mpg
            buy = max(0.0, needed - fuel)
        elif total_miles <= reach + EPS:
            target, target_mile = None, total_miles
            needed = (total_miles - pos) / mpg
            buy = max(0.0, needed - fuel)
        else:
            if not in_range:
                next_mile = route[i].mile if i < len(route) else total_miles
                raise NoFeasiblePlan(pos, next_mile - pos)
            # near-ties go to the furthest station, saves a stop
            best_price = min(s.price for s in in_range)
            target = max(
                (s for s in in_range if s.price <= best_price + min_saving_per_gallon + EPS),
                key=lambda s: s.mile,
            )
            target_mile = target.mile
            needed = (target_mile - pos) / mpg
            buy = capacity - fuel

        if buy > EPS and here is not None:
            plan.purchases.append(
                Purchase(station=here, gallons=buy, cost=buy * here.price, fuel_on_arrival=fuel)
            )
            fuel += buy

        fuel = max(0.0, fuel - needed)
        if target is None:
            return plan

        pos, here, price_here = target_mile, target, target.price
