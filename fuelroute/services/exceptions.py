class FuelRouteError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


class LocationNotFound(FuelRouteError):
    status_code = 422
    code = "location_not_found"


class LocationOutsideUSA(FuelRouteError):
    status_code = 422
    code = "location_outside_usa"


class RoutingFailed(FuelRouteError):
    status_code = 502
    code = "routing_failed"


class NoRouteFound(FuelRouteError):
    status_code = 422
    code = "no_route"


class NoFuelPlan(FuelRouteError):
    status_code = 422
    code = "no_fuel_plan"


class StationDataMissing(FuelRouteError):
    status_code = 503
    code = "station_data_missing"
