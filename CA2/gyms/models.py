# ------------------------------------------------------------
# gym models
# ------------------------------------------------------------

from django.conf import settings
from django.contrib.gis.db import models
from django.core.validators import MaxValueValidator, MinValueValidator

from districts.models import District


# ------------------------------------------------------------
# gyms
# ------------------------------------------------------------

# one muay thai gym and its details
class Gym(models.Model):
    # who the classes are aimed at
    LEVEL_CHOICES = [
        ("beginner", "Beginner friendly"),
        ("mixed", "All levels"),
        ("competition", "Competition focused"),
    ]

    name = models.CharField(max_length=150)
    address = models.CharField(max_length=255, blank=True)
    eircode = models.CharField(max_length=8, blank=True)
    # filled in automatically from location on save (see save() below)
    district = models.CharField(max_length=100, blank=True, help_text="e.g. Dublin 8")
    phone = models.CharField(max_length=30, blank=True)
    website = models.URLField(blank=True)
    level = models.CharField(max_length=20, choices=LEVEL_CHOICES, default="mixed")
    beginner_friendly = models.BooleanField(default=True)
    # monthly membership in euro, can't be negative
    price_per_month = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(0)],
    )
    classes = models.TextField(blank=True, help_text="Free-text class timetable")

    # source of truth for location; spatial_index=true creates the gist index
    location = models.PointField(srid=4326, spatial_index=True)

    # the admin who added the gym; kept as empty if that account is deleted
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="gyms",
    )
    # where the details came from
    data_source = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_updated = models.DateTimeField(auto_now=True)

    # sorted by name
    class Meta:
        ordering = ["name"]
        verbose_name_plural = "gyms"

    # point-in-polygon lookup keeps the district in sync with the location every time a gym is saved
    def save(self, *args, **kwargs):
        found = District.containing(self.location) if self.location else None
        self.district = found.name if found else ""
        super().save(*args, **kwargs)

    # the latitude, read from the point
    @property
    def latitude(self):
        return self.location.y

    # the longitude, read from the point
    @property
    def longitude(self):
        return self.location.x


# ------------------------------------------------------------
# ratings
# ------------------------------------------------------------

# one user's 1 to 5 star rating of a gym; rating again changes it rather than adding another
class Rating(models.Model):
    # deleting the gym or the user deletes their ratings too
    gym = models.ForeignKey(Gym, on_delete=models.CASCADE, related_name="ratings")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="gym_ratings")
    stars = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # newest first
    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            # the database itself refuses a second rating or a star count outside 1 to 5
            models.UniqueConstraint(fields=["gym", "user"], name="one_rating_per_user_per_gym"),
            models.CheckConstraint(condition=models.Q(stars__gte=1) & models.Q(stars__lte=5),
                                   name="stars_between_1_and_5"),
        ]

    # how a rating shows up in admin
    def __str__(self):
        return f"{self.user} rated {self.gym} {self.stars}/5"
