from urllib.parse import urlencode

from django.shortcuts import render
from django.urls import reverse
from rest_framework.response import Response
from rest_framework.views import APIView

from fuelroute.serializers import RouteRequestSerializer
from fuelroute.services.exceptions import FuelRouteError
from fuelroute.services.planner import plan_trip


def _error(exc: FuelRouteError) -> Response:
    return Response({"error": {"code": exc.code, "message": exc.message}}, status=exc.status_code)


class RouteView(APIView):
    def get(self, request):
        return self._handle(request, request.query_params)

    def post(self, request):
        return self._handle(request, request.data)

    def _handle(self, request, data):
        serializer = RouteRequestSerializer(data=data)
        if not serializer.is_valid():
            return Response({"error": {"code": "invalid_input", "fields": serializer.errors}}, status=400)

        data = serializer.validated_data
        start, finish = data["start"], data["finish"]
        try:
            result = plan_trip(start, finish, min_saving=data.get("min_saving"))
        except FuelRouteError as exc:
            return _error(exc)

        params = {"start": start, "finish": finish}
        if data.get("min_saving") is not None:
            params["min_saving"] = data["min_saving"]
        query = urlencode(params)
        result["map_url"] = request.build_absolute_uri(f"{reverse('route-map')}?{query}")
        return Response(result)


def route_map(request):
    serializer = RouteRequestSerializer(data=request.GET)
    if not serializer.is_valid():
        return render(request, "fuelroute/map.html", {"error": "Pass ?start=...&finish=..."}, status=400)
    try:
        data = serializer.validated_data
        result = plan_trip(data["start"], data["finish"], min_saving=data.get("min_saving"))
    except FuelRouteError as exc:
        return render(request, "fuelroute/map.html", {"error": exc.message}, status=exc.status_code)
    return render(request, "fuelroute/map.html", {"result": result})
