# ------------------------------------------------------------
# district model
# ------------------------------------------------------------

from django.contrib.gis.db import models


# a dublin postal district (dublin 1 to 24, d6w) or dún laoghaire-rathdown
class District(models.Model):
    # short code shown in lists, e.g. d08
    code = models.CharField(max_length=10, unique=True, help_text="e.g. D08, D6W, DLR")
    name = models.CharField(max_length=100)
    # where the boundary came from in openstreetmap
    osm_id = models.BigIntegerField(null=True, blank=True, help_text="OpenStreetMap relation id")
    # the order districts appear in dropdowns
    sort_order = models.PositiveSmallIntegerField(default=0)
    # multipolygon because some areas (e.g. dublin 5, the dlr coast) are made of several parts
    boundary = models.MultiPolygonField(srid=4326, spatial_index=True)

    # sorted by sort_order, then code
    class Meta:
        ordering = ["sort_order", "code"]

    # how a district shows up in admin and dropdowns
    def __str__(self):
        return self.name

    # the district whose boundary contains the point, or none (point-in-polygon)
    @classmethod
    def containing(cls, point):
        return cls.objects.filter(boundary__contains=point).first()
