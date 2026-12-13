from django.db import models


class FuelStation(models.Model):
    opis_id = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=200)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2, db_index=True)
    price = models.DecimalField(max_digits=7, decimal_places=4)
    lat = models.FloatField()
    lng = models.FloatField()

    class Meta:
        ordering = ["price"]

    def __str__(self) -> str:
        return f"{self.name} ({self.city}, {self.state}) ${self.price}"


class Place(models.Model):
    name = models.CharField(max_length=150)
    name_key = models.CharField(max_length=150)
    state = models.CharField(max_length=2)
    lat = models.FloatField()
    lng = models.FloatField()

    class Meta:
        indexes = [models.Index(fields=["name_key", "state"])]

    def __str__(self) -> str:
        return f"{self.name}, {self.state}"
