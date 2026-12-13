import csv
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from fuelroute.models import FuelStation, Place
from fuelroute.services.geo import place_key
from fuelroute.services.stations import clear_station_cache

DATA_DIR = Path(settings.BASE_DIR) / "data"


class Command(BaseCommand):
    help = "Load geocoded fuel stations and US place centre points from data/ into the database."

    def add_arguments(self, parser):
        parser.add_argument("--stations", default=str(DATA_DIR / "fuel_stations.csv"))
        parser.add_argument("--places", default=str(DATA_DIR / "us_places.csv"))

    @transaction.atomic
    def handle(self, *args, **opts):
        with open(opts["stations"], encoding="utf-8") as fh:
            stations = [
                FuelStation(
                    opis_id=r["opis_id"],
                    name=r["name"],
                    address=r["address"],
                    city=r["city"],
                    state=r["state"],
                    price=Decimal(r["price"]),
                    lat=float(r["lat"]),
                    lng=float(r["lng"]),
                )
                for r in csv.DictReader(fh)
            ]

        with open(opts["places"], encoding="utf-8") as fh:
            places = [
                Place(name=r["name"], name_key=place_key(r["name"]), state=r["state"],
                      lat=float(r["lat"]), lng=float(r["lng"]))
                for r in csv.DictReader(fh)
            ]

        FuelStation.objects.all().delete()
        Place.objects.all().delete()
        FuelStation.objects.bulk_create(stations, batch_size=1000)
        Place.objects.bulk_create(places, batch_size=2000)
        clear_station_cache()

        self.stdout.write(self.style.SUCCESS(f"Loaded {len(stations)} stations and {len(places)} places."))
