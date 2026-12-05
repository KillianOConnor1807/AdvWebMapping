# ------------------------------------------------------------
# api views
# ------------------------------------------------------------

# the json endpoints under /api/ that the map page calls
import math
from collections.abc import Mapping

from django.conf import settings
from django.contrib.gis.db.models.functions import Distance
from django.contrib.gis.geos import Point, Polygon
from django.contrib.gis.measure import D
from django.db.models import Avg, Count, F, Func, IntegerField, OuterRef, Subquery
from rest_framework import exceptions, permissions, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response

from districts.models import District
from gyms.models import Gym, Rating
from transit.models import TransitLine, TransitStop
from . import routing
from .filters import GymFilter
from .transit_route import quickest_transit_route, transit_minutes
from .serializers import (
    DistrictSerializer, GymSerializer, TransitLineSerializer, TransitStopSerializer,
)

# biggest search radius for nearby, in km
MAX_RADIUS_KM = 50
# widest buffer around a line for near_line, in metres
MAX_LINE_BUFFER_M = 5000
# most gyms nearby returns
MAX_RESULTS = 100
# largest bounding box accepted by within_bounds
MAX_BOX_DEGREES = 5
# largest value a bigautofield id can hold
MAX_ID = 2**63 - 1
# longest travel time reachable accepts, in minutes
MAX_MINUTES = 60
# the fastest each travel mode could go in a straight line, in km/h, so postgis can rule out gyms
# that are too far away to reach in time before the routing server is asked.
# foot is high because walking searches also take the bus, luas or dart (the dart averages about 35 km/h)
TOP_SPEED_KMH = {"foot": 40, "bike": 25, "car": 100}
# a walk shorter than this (in seconds) is never beaten by waiting for and riding public transport,
# so the slower public transport search is skipped for it
WALK_IS_QUICKEST_S = 10 * 60


# ------------------------------------------------------------
# reading and checking input
# ------------------------------------------------------------

# reads one number from query parameters or a json body. problems are added to errors (keyed by
# parameter name) and none is returned, so a request with several bad values reports all of them at once.
# nan and infinity are rejected
def read_number(source, name, errors, *, default=None, minimum=None, maximum=None,
                positive=False, integer=False):
    raw = source.get(name, default)
    # missing
    if raw is None or raw == "":
        errors[name] = ["This parameter is required."]
        return None
    # true and false count as 1 and 0 in python, so refuse them explicitly
    if isinstance(raw, bool):
        errors[name] = ["Must be a whole number." if integer else "Must be a number."]
        return None
    # not a number at all
    try:
        number = int(raw) if integer else float(raw)
    except (TypeError, ValueError):
        errors[name] = ["Must be a whole number." if integer else "Must be a number."]
        return None
    if not integer and not math.isfinite(number):
        errors[name] = ["Must be a finite number."]
        return None
    if positive and number <= 0:
        errors[name] = ["Must be greater than 0."]
        return None
    # outside the allowed range, with a message that says what the range is
    if (minimum is not None and number < minimum) or (maximum is not None and number > maximum):
        if minimum is not None and maximum is not None:
            errors[name] = [f"Must be between {minimum:g} and {maximum:g}."]
        elif maximum is not None:
            errors[name] = [f"Must be at most {maximum:g}."]
        else:
            errors[name] = [f"Must be at least {minimum:g}."]
        return None
    return number


# sends back a 400 listing every problem found, if there were any
def raise_if_invalid(errors):
    if errors:
        raise exceptions.ValidationError(errors)


# districts with the number of gyms inside each polygon (an st_within subquery)
def districts_with_gym_count():
    gyms_inside = (
        Gym.objects.filter(location__within=OuterRef("boundary"))
        .order_by()
        .annotate(n=Func(F("id"), function="COUNT"))
        .values("n")
    )
    return District.objects.annotate(gym_count=Subquery(gyms_inside, output_field=IntegerField()))


# sort key: how long it takes to get to a gym
def by_travel_time(gym):
    return gym.travel_seconds


# ------------------------------------------------------------
# permissions
# ------------------------------------------------------------

# anyone can look at gyms, but only admins (staff accounts) can add, edit or delete them
class IsAdminOrReadOnly(permissions.BasePermission):

    # get, head and options are always allowed, anything that changes data needs staff
    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_staff)


# ------------------------------------------------------------
# gyms
# ------------------------------------------------------------

# /api/gyms/: list, add, edit and delete gyms, plus the spatial searches below
class GymViewSet(viewsets.ModelViewSet):
    queryset = Gym.objects.all()
    serializer_class = GymSerializer
    permission_classes = [IsAdminOrReadOnly]
    # ?name=, ?district=, ?level=, ?price_min=, ?price_max=, ?beginner_friendly=
    filterset_class = GymFilter
    # ?search= looks in these
    search_fields = ["name", "address"]
    # ?ordering= can sort by these
    ordering_fields = ["name", "price_per_month"]
    # plain geojson featurecollection, no pages
    pagination_class = None

    # every gym comes with its average rating, how many ratings it has and the current user's own
    def get_queryset(self):
        qs = Gym.objects.annotate(rating_avg=Avg("ratings__stars"), rating_total=Count("ratings"))
        user = self.request.user
        if user.is_authenticated:
            mine = Rating.objects.filter(gym=OuterRef("pk"), user=user).values("stars")[:1]
            qs = qs.annotate(rating_mine=Subquery(mine))
        return qs

    # a new gym belongs to the admin who added it
    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)

    # ------------------------------------------------------------
    # ratings
    # ------------------------------------------------------------

    # post {"stars": 4} sets your rating for this gym, delete removes it
    @action(detail=True, methods=["post", "delete"], permission_classes=[permissions.IsAuthenticated])
    def rate(self, request, pk=None):
        gym = self.get_object()
        if request.method == "DELETE":
            Rating.objects.filter(gym=gym, user=request.user).delete()
        else:
            data = request.data
            if not isinstance(data, Mapping):
                raise exceptions.ValidationError({"non_field_errors": ["Send a JSON object with stars."]})
            errors = {}
            raw = data.get("stars")
            # 4.5 would otherwise be cut down to 4 without saying anything
            if isinstance(raw, float) and not raw.is_integer():
                errors["stars"] = ["Must be a whole number."]
            else:
                stars = read_number(data, "stars", errors, integer=True, minimum=1, maximum=5)
            raise_if_invalid(errors)
            # rating again changes the old rating instead of adding a second one
            Rating.objects.update_or_create(gym=gym, user=request.user, defaults={"stars": stars})
        # send back the gym with its new average so the page can update straight away
        return Response(self.get_serializer(self.get_queryset().get(pk=gym.pk)).data)

    # ------------------------------------------------------------
    # spatial searches
    # ------------------------------------------------------------

    # get /api/gyms/nearby/?lat=53.34&lng=-6.26&distance=5&limit=10 (distance in km), nearest first
    @action(detail=False, methods=["get"])
    def nearby(self, request):
        errors, params = {}, request.query_params
        lat = read_number(params, "lat", errors, minimum=-90, maximum=90)
        lng = read_number(params, "lng", errors, minimum=-180, maximum=180)
        distance = read_number(params, "distance", errors, default=5, positive=True, maximum=MAX_RADIUS_KM)
        limit = read_number(params, "limit", errors, default=10, integer=True, minimum=1, maximum=MAX_RESULTS)
        raise_if_invalid(errors)

        # st_dwithin to keep gyms inside the radius, st_distance to sort them
        origin = Point(lng, lat, srid=4326)
        qs = (
            self.filter_queryset(self.get_queryset())
            .filter(location__distance_lte=(origin, D(km=distance)))
            .annotate(distance=Distance("location", origin))
            .order_by("distance")[:limit]
        )
        return Response(self.get_serializer(qs, many=True).data)

    # post {"west":..,"south":..,"east":..,"north":..} -> gyms inside the box.
    # post only because the box is sent as json; it just reads data, so anonymous users may call it
    @action(detail=False, methods=["post"], permission_classes=[permissions.AllowAny])
    def within_bounds(self, request):
        data = request.data
        if not isinstance(data, Mapping):
            raise exceptions.ValidationError(
                {"non_field_errors": ["Send a JSON object with west, south, east and north."]})
        errors = {}
        west = read_number(data, "west", errors, minimum=-180, maximum=180)
        east = read_number(data, "east", errors, minimum=-180, maximum=180)
        south = read_number(data, "south", errors, minimum=-90, maximum=90)
        north = read_number(data, "north", errors, minimum=-90, maximum=90)
        raise_if_invalid(errors)
        # the box has to be the right way round and not huge
        if west >= east or south >= north:
            raise exceptions.ValidationError(
                {"non_field_errors": ["west must be less than east, and south less than north."]})
        if east - west > MAX_BOX_DEGREES or north - south > MAX_BOX_DEGREES:
            raise exceptions.ValidationError(
                {"non_field_errors": [f"The box is too large (at most {MAX_BOX_DEGREES} degrees across)."]})

        # st_within against the box as a polygon
        bbox = Polygon.from_bbox((west, south, east, north))
        bbox.srid = 4326
        qs = self.filter_queryset(self.get_queryset()).filter(location__within=bbox)
        return Response(self.get_serializer(qs, many=True).data)

    # get /api/gyms/reachable/?lat=53.34&lng=-6.26&mode=foot&minutes=15 -> gyms you can get to within that
    # time by walking (or taking public transport if that's quicker), cycling or driving along real roads
    # and paths, quickest first
    @action(detail=False, methods=["get"])
    def reachable(self, request):
        errors, params = {}, request.query_params
        lat = read_number(params, "lat", errors, minimum=-90, maximum=90)
        lng = read_number(params, "lng", errors, minimum=-180, maximum=180)
        minutes = read_number(params, "minutes", errors, default=15, integer=True, minimum=1, maximum=MAX_MINUTES)
        mode = params.get("mode", "foot")
        if mode not in TOP_SPEED_KMH:
            errors["mode"] = ["Must be foot, bike or car."]
        raise_if_invalid(errors)

        # postgis first: only gyms close enough to reach in time even in a straight line at top speed
        origin = Point(lng, lat, srid=4326)
        furthest_km = TOP_SPEED_KMH[mode] * minutes / 60
        candidates = list(
            self.filter_queryset(self.get_queryset()).filter(location__distance_lte=(origin, D(km=furthest_km)))
        )

        # then the routing server measures the real travel time to each of them in one request
        places = []
        for gym in candidates:
            places.append((gym.location.y, gym.location.x))
        times = routing.travel_times(mode, (lat, lng), places)
        if times is None:
            raise RoutingUnavailable()

        # keep the ones inside the time limit, quickest first
        reachable = []
        for i in range(len(candidates)):
            gym = candidates[i]
            seconds = None
            metres = None
            travel_by = mode
            if times[i] is not None:
                seconds = times[i]["seconds"]
                metres = times[i]["metres"]
            # walking: a bus, luas or dart trip might get there sooner, unless the walk is already short
            if mode == "foot" and (seconds is None or seconds > WALK_IS_QUICKEST_S):
                ride = transit_minutes(lat, lng, gym.location.y, gym.location.x)
                if ride is not None and (seconds is None or ride * 60 < seconds):
                    seconds = ride * 60
                    metres = None
                    travel_by = "transit"
            if seconds is not None and seconds <= minutes * 60:
                gym.travel_seconds = seconds
                gym.travel_metres = metres
                gym.travel_by = travel_by
                reachable.append(gym)
        reachable.sort(key=by_travel_time)
        return Response(self.get_serializer(reachable, many=True).data)

    # get /api/gyms/near_line/?line=1&distance=500 (distance in metres).
    # buffer query: gyms within distance of any branch of a transit line, nearest first
    @action(detail=False, methods=["get"])
    def near_line(self, request):
        errors, params = {}, request.query_params
        line_id = read_number(params, "line", errors, integer=True, minimum=1, maximum=MAX_ID)
        distance = read_number(params, "distance", errors, default=500, positive=True,
                               maximum=MAX_LINE_BUFFER_M)
        raise_if_invalid(errors)

        line = TransitLine.objects.filter(pk=line_id).first()
        if line is None:
            raise exceptions.NotFound("Transit line not found.")

        qs = (
            self.filter_queryset(self.get_queryset())
            .filter(location__distance_lte=(line.route, D(m=distance)))
            .annotate(distance=Distance("location", line.route))
            .order_by("distance")
        )
        return Response(self.get_serializer(qs, many=True).data)

    # ------------------------------------------------------------
    # public transport directions
    # ------------------------------------------------------------

    # get /api/gyms/{id}/transit_route/?lat=53.34&lng=-6.26 -> walk, bus, luas or dart (changing once
    # if it helps), walk. the search itself is in transit_route.py
    @action(detail=True, methods=["get"])
    def transit_route(self, request, pk=None):
        errors, params = {}, request.query_params
        lat = read_number(params, "lat", errors, minimum=-90, maximum=90)
        lng = read_number(params, "lng", errors, minimum=-180, maximum=180)
        raise_if_invalid(errors)
        gym = self.get_object()
        return Response(quickest_transit_route(lat, lng, gym.name, gym.location.y, gym.location.x))

    # ------------------------------------------------------------
    # district and statistics
    # ------------------------------------------------------------

    # get /api/gyms/{id}/district/ -> the district polygon containing this gym
    @action(detail=True, methods=["get"])
    def district(self, request, pk=None):
        found = districts_with_gym_count().filter(boundary__contains=self.get_object().location).first()
        if found is None:
            raise exceptions.NotFound("This gym is outside all known districts.")
        return Response(DistrictSerializer(found).data)

    # get /api/gyms/statistics/ -> how many gyms, the average price and the count at each level
    @action(detail=False, methods=["get"])
    def statistics(self, request):
        # plain gyms here: the rating totals added in get_queryset would upset these counts
        qs = self.filter_queryset(Gym.objects.all())
        agg = qs.aggregate(total=Count("id"), avg_price=Avg("price_per_month"))
        by_level = {r["level"]: r["n"] for r in qs.values("level").annotate(n=Count("id"))}
        return Response({
            "total_gyms": agg["total"],
            "average_price_per_month": round(float(agg["avg_price"]), 2) if agg["avg_price"] else None,
            "by_level": by_level,
        })


# ------------------------------------------------------------
# transit lines and stops
# ------------------------------------------------------------

# /api/transit/lines/: read-only list of lines, ?mode=luas, dart or bus
class TransitLineViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = TransitLine.objects.all()
    serializer_class = TransitLineSerializer
    filterset_fields = ["mode"]
    pagination_class = None

    # there are hundreds of bus routes, so the list only has them when asked for with ?mode=bus
    def get_queryset(self):
        qs = TransitLine.objects.all()
        if self.action == "list" and "mode" not in self.request.query_params:
            qs = qs.exclude(mode="bus")
        return qs


# /api/transit/stops/: read-only list of stops, ?line=id for one line
class TransitStopViewSet(viewsets.ReadOnlyModelViewSet):
    # select_related gets each stop's line in the same query
    queryset = TransitStop.objects.select_related("line")
    serializer_class = TransitStopSerializer
    filterset_fields = ["line"]
    search_fields = ["name"]
    pagination_class = None

    # bus stops are only listed for one route at a time (?line=id), there are thousands of them
    def get_queryset(self):
        qs = TransitStop.objects.select_related("line")
        if self.action == "list" and "line" not in self.request.query_params:
            qs = qs.exclude(line__mode="bus")
        return qs


# ------------------------------------------------------------
# walking, cycling and driving directions
# ------------------------------------------------------------

# the 503 sent when our routing server can't be reached
class RoutingUnavailable(exceptions.APIException):
    status_code = 503
    default_detail = "The routing service isn't available right now. Please try again shortly."


# get /api/route/foot/?from_lat=53.34&from_lng=-6.26&to_lat=53.35&to_lng=-6.25 -> the route along real roads,
# from our own routing servers (foot, bike or car)
@api_view(["GET"])
@permission_classes([permissions.AllowAny])
def route_between(request, mode):
    if mode not in settings.ROUTING_URLS:
        raise exceptions.NotFound("Travel mode must be foot, bike or car.")
    errors, params = {}, request.query_params
    from_lat = read_number(params, "from_lat", errors, minimum=-90, maximum=90)
    from_lng = read_number(params, "from_lng", errors, minimum=-180, maximum=180)
    to_lat = read_number(params, "to_lat", errors, minimum=-90, maximum=90)
    to_lng = read_number(params, "to_lng", errors, minimum=-180, maximum=180)
    raise_if_invalid(errors)
    data = routing.ask_osrm(mode, "route", [(from_lat, from_lng), (to_lat, to_lng)], "overview=full&geometries=geojson")
    # no answer at all means the server is down; an answer without a route means there's no way through
    if data is None:
        raise RoutingUnavailable()
    if data.get("code") != "Ok" or not data.get("routes"):
        raise exceptions.NotFound("No route found between those two places.")
    found = data["routes"][0]
    return Response({"mode": mode, "metres": round(found["distance"]), "seconds": round(found["duration"]),
                     "geometry": found["geometry"]})


# ------------------------------------------------------------
# districts
# ------------------------------------------------------------

# /api/districts/: read-only list of district polygons with their gym counts
class DistrictViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = DistrictSerializer
    search_fields = ["code", "name"]
    pagination_class = None

    # every district with its gym count
    def get_queryset(self):
        return districts_with_gym_count()
