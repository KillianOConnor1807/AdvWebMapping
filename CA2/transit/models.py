# ------------------------------------------------------------
# transit models
# ------------------------------------------------------------

from django.contrib.gis.db import models
from django.core.validators import RegexValidator


# ------------------------------------------------------------
# lines
# ------------------------------------------------------------

# one luas line, the dart, or one bus route in one direction
class TransitLine(models.Model):
    # the kinds of transport we store
    MODE_CHOICES = [
        ("luas", "Luas"),
        ("dart", "DART"),
        ("bus", "Dublin Bus"),
    ]

    name = models.CharField(max_length=100, unique=True)
    mode = models.CharField(max_length=10, choices=MODE_CHOICES)
    # the colour the line is drawn in on the map, checked to be a hex colour
    colour = models.CharField(
        max_length=7, default="#e4002b",
        validators=[RegexValidator(r"^#[0-9a-fA-F]{6}$", "Use a hex colour like #e4002b")],
    )
    # multilinestring so a line with branches (e.g. red line to tallaght and saggart) is one feature
    route = models.MultiLineStringField(srid=4326, spatial_index=True)
    # worked out from the bus timetable; left empty for luas and dart, which use set averages
    wait_minutes = models.FloatField(null=True, blank=True)
    speed_kmh = models.FloatField(null=True, blank=True)

    # sorted by name
    class Meta:
        ordering = ["name"]

    # how a line shows up in admin
    def __str__(self):
        return self.name


# ------------------------------------------------------------
# stops
# ------------------------------------------------------------

# one stop on one line (a stop shared by two lines is stored once for each)
class TransitStop(models.Model):
    # deleting a line deletes its stops too
    line = models.ForeignKey(TransitLine, on_delete=models.CASCADE, related_name="stops")
    name = models.CharField(max_length=100)
    location = models.PointField(srid=4326, spatial_index=True)
    # how far along the route the stop is (0 = start, 1 = end); known for buses from the timetable
    position = models.FloatField(null=True, blank=True)

    # sorted by line then name, and a line can't have two stops with the same name
    class Meta:
        ordering = ["line", "name"]
        constraints = [
            models.UniqueConstraint(fields=["line", "name"], name="unique_stop_per_line"),
        ]

    # how a stop shows up in admin, e.g. "heuston (luas red line)"
    def __str__(self):
        return f"{self.name} ({self.line})"
