# ------------------------------------------------------------
# api serializers
# ------------------------------------------------------------

# turn models into geojson for the api, and check what's sent back before it's saved
from django.contrib.gis.measure import D
from django.db.models import Avg
from rest_framework import serializers
from rest_framework_gis.serializers import GeoFeatureModelSerializer

from districts.models import District
from gyms.models import Gym
from transit.models import TransitLine, TransitStop

# rough bounding box around dublin (lng/lat); rejects obviously wrong coordinates
DUBLIN_BOUNDS = {"west": -6.55, "south": 53.10, "east": -6.00, "north": 53.50}


# ------------------------------------------------------------
# gyms
# ------------------------------------------------------------

# a gym as a geojson feature, with its distance and ratings added when the view works them out
class GymSerializer(GeoFeatureModelSerializer):
    # extra values that aren't columns, each filled in by the get_ method of the same name below
    distance_m = serializers.SerializerMethodField()
    travel_seconds = serializers.SerializerMethodField()
    travel_metres = serializers.SerializerMethodField()
    travel_by = serializers.SerializerMethodField()
    can_edit = serializers.SerializerMethodField()
    avg_rating = serializers.SerializerMethodField()
    rating_count = serializers.SerializerMethodField()
    my_rating = serializers.SerializerMethodField()

    # which model and fields go into the geojson
    class Meta:
        model = Gym
        # the point becomes the feature's geometry
        geo_field = "location"
        fields = [
            "id", "name", "address", "eircode", "district", "phone", "website",
            "level", "beginner_friendly", "price_per_month", "classes",
            "data_source", "owner", "distance_m", "travel_seconds", "travel_metres",
            "travel_by", "can_edit",
            "avg_rating", "rating_count", "my_rating",
        ]
        # district is worked out from the location, so it can't be sent in
        read_only_fields = ["owner", "district", "data_source"]
        extra_kwargs = {"classes": {"max_length": 2000}}

    # metres from the search point, only when the view searched by distance
    def get_distance_m(self, obj):
        dist = getattr(obj, "distance", None)
        return round(dist.m) if dist is not None else None

    # seconds to get there by road or path, only when the view searched by travel time
    def get_travel_seconds(self, obj):
        seconds = getattr(obj, "travel_seconds", None)
        if seconds is None:
            return None
        return round(seconds)

    # metres along the way there, only when the view searched by travel time (none for public transport)
    def get_travel_metres(self, obj):
        metres = getattr(obj, "travel_metres", None)
        if metres is None:
            return None
        return round(metres)

    # how the travel time search gets there: foot, bike, car or transit (public transport)
    def get_travel_by(self, obj):
        return getattr(obj, "travel_by", None)

    # matches isadminorreadonly, so the page only offers edit and delete to admins
    def get_can_edit(self, obj):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        return bool(user and user.is_staff)

    # the rating values come from the view's query; the database is only asked if they're missing
    def get_avg_rating(self, obj):
        if hasattr(obj, "rating_avg"):
            average = obj.rating_avg
        else:
            average = obj.ratings.aggregate(average=Avg("stars"))["average"]
        if average is None:
            return None
        return round(float(average), 1)

    # how many people rated the gym
    def get_rating_count(self, obj):
        if hasattr(obj, "rating_total"):
            return obj.rating_total
        return obj.ratings.count()

    # the logged-in user's own rating, or none
    def get_my_rating(self, obj):
        if hasattr(obj, "rating_mine"):
            return obj.rating_mine
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return None
        mine = obj.ratings.filter(user=user).first()
        if mine is None:
            return None
        return mine.stars

    # the location has to be a single point inside the dublin box
    def validate_location(self, value):
        if value.geom_type != "Point":
            raise serializers.ValidationError("Location must be a single point.")
        b = DUBLIN_BOUNDS
        if not (b["west"] <= value.x <= b["east"] and b["south"] <= value.y <= b["north"]):
            raise serializers.ValidationError("Location must be within the Dublin area.")
        return value

    # catches typos like 9000 instead of 90
    def validate_price_per_month(self, value):
        if value is not None and value > 1000:
            raise serializers.ValidationError("Price looks unrealistic (max 1000).")
        return value

    # reject duplicates: same name (any case) within 100 m of the new location
    def validate(self, attrs):
        name = attrs.get("name", getattr(self.instance, "name", None))
        location = attrs.get("location", getattr(self.instance, "location", None))
        if name and location is not None:
            clash = Gym.objects.filter(name__iexact=name.strip(),
                                       location__distance_lte=(location, D(m=100)))
            # when editing, the gym itself doesn't count as a duplicate
            if self.instance is not None:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise serializers.ValidationError(
                    {"name": ["A gym with this name already exists at this location."]})
        return attrs


# ------------------------------------------------------------
# transit
# ------------------------------------------------------------

# a line as a geojson feature with its route as the geometry
class TransitLineSerializer(GeoFeatureModelSerializer):
    # how many stops the line has
    stop_count = serializers.IntegerField(source="stops.count", read_only=True)

    # which model and fields go into the geojson
    class Meta:
        model = TransitLine
        geo_field = "route"
        fields = ["id", "name", "mode", "colour", "stop_count"]


# a stop as a geojson point, with the name of its line
class TransitStopSerializer(GeoFeatureModelSerializer):
    line_name = serializers.CharField(source="line.name", read_only=True)

    # which model and fields go into the geojson
    class Meta:
        model = TransitStop
        geo_field = "location"
        fields = ["id", "name", "line", "line_name"]


# ------------------------------------------------------------
# districts
# ------------------------------------------------------------

# a district as a geojson polygon, with how many gyms are inside it
class DistrictSerializer(GeoFeatureModelSerializer):
    # counted by the view's query
    gym_count = serializers.IntegerField(read_only=True)

    # which model and fields go into the geojson
    class Meta:
        model = District
        geo_field = "boundary"
        fields = ["id", "code", "name", "osm_id", "gym_count"]
