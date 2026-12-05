# ------------------------------------------------------------
# api tests
# ------------------------------------------------------------

from django.contrib.auth.models import User
import os
import tempfile
import zipfile
from unittest import mock

from django.contrib.gis.geos import LineString, MultiLineString, Point
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from api.serializers import GymSerializer
from gyms.models import Gym, Rating
from transit.models import TransitLine, TransitStop

# throttling uses a database cache table that the test database doesn't have; use memory instead
LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


# ------------------------------------------------------------
# api error handling
# ------------------------------------------------------------

@override_settings(CACHES=LOCMEM)
class ErrorHandlingTests(TestCase):
    # runs before every test in this class
    def setUp(self):
        self.client = APIClient()
        Gym.objects.create(name="Test Gym", location=Point(-6.26, 53.34, srid=4326))

    # checks a response has the given status and the api's error shape
    def assert_error(self, response, status, code=None):
        self.assertEqual(response.status_code, status)
        self.assertIn("error", response.json())
        self.assertIn("code", response.json())
        if code:
            self.assertEqual(response.json()["code"], code)

    # checks: nearby requires coordinates
    def test_nearby_requires_coordinates(self):
        r = self.client.get("/api/gyms/nearby/")
        self.assert_error(r, 400, "validation_error")
        self.assertIn("lat", r.json()["details"])
        self.assertIn("lng", r.json()["details"])

    # checks: nearby rejects bad values
    def test_nearby_rejects_bad_values(self):
        for query in ("lat=abc&lng=-6.2", "lat=95&lng=-6.2", "lat=nan&lng=-6.2",
                      "lat=53&lng=-6&distance=-1", "lat=53&lng=-6&distance=9999",
                      "lat=53&lng=-6&limit=0", "lat=53&lng=-6&limit=1.5"):
            with self.subTest(query=query):
                self.assert_error(self.client.get("/api/gyms/nearby/?" + query), 400, "validation_error")

    # checks: nearby valid
    def test_nearby_valid(self):
        r = self.client.get("/api/gyms/nearby/?lat=53.34&lng=-6.26&distance=1")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["features"]), 1)

    # checks: within bounds rejects bad boxes
    def test_within_bounds_rejects_bad_boxes(self):
        bad = [{}, {"west": "x", "south": 1, "east": 2, "north": 3},
               {"west": -6.3, "south": 53.3, "east": -6.4, "north": 53.4},  # west > east
               {"west": -60, "south": 0, "east": 60, "north": 10}]           # too large
        for body in bad:
            with self.subTest(body=body):
                self.assert_error(self.client.post("/api/gyms/within_bounds/", body, format="json"), 400)
        self.assert_error(self.client.post("/api/gyms/within_bounds/", [1, 2], format="json"), 400)
        # nan is not valid json, so send the raw text
        r = self.client.post("/api/gyms/within_bounds/",
                             data='{"west": NaN, "south": 53, "east": -6, "north": 54}',
                             content_type="application/json")
        self.assert_error(r, 400)

    # checks: near line unknown line is 404
    def test_near_line_unknown_line_is_404(self):
        self.assert_error(self.client.get("/api/gyms/near_line/?line=999999"), 404, "not_found")

    # checks: near line bad line is 400
    def test_near_line_bad_line_is_400(self):
        self.assert_error(self.client.get("/api/gyms/near_line/?line=abc"), 400)

    # checks: missing gym is json 404
    def test_missing_gym_is_json_404(self):
        self.assert_error(self.client.get("/api/gyms/999999/"), 404, "not_found")

    # checks: unknown api path is json 404
    def test_unknown_api_path_is_json_404(self):
        self.assert_error(self.client.get("/api/does-not-exist/"), 404, "not_found")

    # checks: unknown site path is html 404
    def test_unknown_site_path_is_html_404(self):
        r = self.client.get("/no-such-page/")
        self.assertEqual(r.status_code, 404)
        self.assertIn("text/html", r["Content-Type"])

    # checks: anonymous cannot create
    def test_anonymous_cannot_create(self):
        r = self.client.post("/api/gyms/", {}, format="json")
        self.assertIn(r.status_code, (401, 403))
        self.assertIn("error", r.json())


# ------------------------------------------------------------
# gym validation
# ------------------------------------------------------------

@override_settings(CACHES=LOCMEM)
class GymSerializerTests(TestCase):
    # a valid gym as geojson, with any fields swapped for the ones passed in
    def payload(self, **over):
        data = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-6.26, 53.34]},
                "properties": {"name": "New Gym"}}
        data["properties"].update(over.pop("properties", {}))
        data.update(over)
        return data

    # checks: valid gym
    def test_valid_gym(self):
        self.assertTrue(GymSerializer(data=self.payload()).is_valid())

    # checks: latitude and longitude come from the point
    def test_latitude_and_longitude(self):
        gym = Gym.objects.create(name="Corner Gym", location=Point(-6.25, 53.35, srid=4326))
        self.assertEqual(gym.latitude, 53.35)
        self.assertEqual(gym.longitude, -6.25)

    # checks: rejects non point
    def test_rejects_non_point(self):
        s = GymSerializer(data=self.payload(geometry={"type": "LineString",
                                                        "coordinates": [[-6.26, 53.34], [-6.25, 53.35]]}))
        self.assertFalse(s.is_valid())

    # checks: rejects outside dublin
    def test_rejects_outside_dublin(self):
        s = GymSerializer(data=self.payload(geometry={"type": "Point", "coordinates": [2.35, 48.85]}))
        self.assertFalse(s.is_valid())

    # checks: rejects negative or huge price
    def test_rejects_negative_or_huge_price(self):
        self.assertFalse(GymSerializer(data=self.payload(properties={"price_per_month": "5000"})).is_valid())
        self.assertFalse(GymSerializer(data=self.payload(properties={"price_per_month": "-5"})).is_valid())

    # checks: rejects duplicate nearby
    def test_rejects_duplicate_nearby(self):
        Gym.objects.create(name="New Gym", location=Point(-6.26, 53.34, srid=4326))
        s = GymSerializer(data=self.payload())
        self.assertFalse(s.is_valid())
        self.assertIn("name", s.errors)


# ------------------------------------------------------------
# ratings
# ------------------------------------------------------------

@override_settings(CACHES=LOCMEM)
class RatingTests(TestCase):
    # runs before every test in this class
    def setUp(self):
        self.client = APIClient()
        self.gym = Gym.objects.create(name="Rated Gym", location=Point(-6.26, 53.34, srid=4326))
        self.alice = User.objects.create_user("alice", password="test-pass-123")
        self.bob = User.objects.create_user("bob", password="test-pass-123")
        self.url = "/api/gyms/" + str(self.gym.id) + "/rate/"

    # the gym as the api returns it
    def gym_properties(self):
        return self.client.get("/api/gyms/" + str(self.gym.id) + "/").json()["properties"]

    # checks: anyone can see ratings but must log in to rate
    def test_anyone_can_see_ratings_but_must_log_in_to_rate(self):
        props = self.gym_properties()
        self.assertIsNone(props["avg_rating"])
        self.assertEqual(props["rating_count"], 0)
        self.assertIsNone(props["my_rating"])
        r = self.client.post(self.url, {"stars": 4}, format="json")
        self.assertIn(r.status_code, (401, 403))

    # checks: rating again changes it
    def test_rating_again_changes_it(self):
        self.client.force_authenticate(self.alice)
        r = self.client.post(self.url, {"stars": 4}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["properties"]["my_rating"], 4)
        r = self.client.post(self.url, {"stars": 2}, format="json")
        props = r.json()["properties"]
        self.assertEqual(props["rating_count"], 1)
        self.assertEqual(props["avg_rating"], 2.0)

    # checks: average across users
    def test_average_across_users(self):
        self.client.force_authenticate(self.alice)
        self.client.post(self.url, {"stars": 5}, format="json")
        self.client.force_authenticate(self.bob)
        self.client.post(self.url, {"stars": 2}, format="json")
        props = self.gym_properties()
        self.assertEqual(props["rating_count"], 2)
        self.assertEqual(props["avg_rating"], 3.5)
        self.assertEqual(props["my_rating"], 2)

    # checks: rejects bad stars
    def test_rejects_bad_stars(self):
        self.client.force_authenticate(self.alice)
        for body in ({"stars": 0}, {"stars": 6}, {"stars": 4.5}, {"stars": "abc"}, {}):
            with self.subTest(body=body):
                r = self.client.post(self.url, body, format="json")
                self.assertEqual(r.status_code, 400)
                self.assertEqual(r.json()["code"], "validation_error")
        self.assertEqual(Rating.objects.count(), 0)

    # checks: remove rating
    def test_remove_rating(self):
        self.client.force_authenticate(self.alice)
        self.client.post(self.url, {"stars": 3}, format="json")
        r = self.client.delete(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["properties"]["rating_count"], 0)

    # checks: database enforces the rules
    def test_database_enforces_the_rules(self):
        # the check and unique constraints work even without the api
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Rating.objects.create(gym=self.gym, user=self.alice, stars=9)
        Rating.objects.create(gym=self.gym, user=self.alice, stars=4)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Rating.objects.create(gym=self.gym, user=self.alice, stars=5)


# ------------------------------------------------------------
# who can change gyms
# ------------------------------------------------------------

@override_settings(CACHES=LOCMEM)
class GymPermissionTests(TestCase):
    # runs before every test in this class
    def setUp(self):
        self.client = APIClient()
        self.gym = Gym.objects.create(name="Existing Gym", location=Point(-6.26, 53.34, srid=4326))
        self.user = User.objects.create_user("member", password="test-pass-123")
        self.admin = User.objects.create_user("boss", password="test-pass-123", is_staff=True)
        self.new_gym = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-6.25, 53.35]},
                        "properties": {"name": "Brand New Gym"}}
        self.gym_url = "/api/gyms/" + str(self.gym.id) + "/"

    # checks: normal user cannot add edit or delete
    def test_normal_user_cannot_add_edit_or_delete(self):
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.post("/api/gyms/", self.new_gym, format="json").status_code, 403)
        self.assertEqual(self.client.patch(self.gym_url, {"properties": {"name": "Renamed"}},
                                           format="json").status_code, 403)
        self.assertEqual(self.client.delete(self.gym_url).status_code, 403)
        self.assertFalse(Gym.objects.filter(name="Brand New Gym").exists())
        self.assertTrue(Gym.objects.filter(id=self.gym.id).exists())

    # checks: normal user can still rate
    def test_normal_user_can_still_rate(self):
        self.client.force_authenticate(self.user)
        r = self.client.post(self.gym_url + "rate/", {"stars": 5}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["properties"]["can_edit"])

    # checks: admin can add edit and delete
    def test_admin_can_add_edit_and_delete(self):
        self.client.force_authenticate(self.admin)
        r = self.client.post("/api/gyms/", self.new_gym, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertTrue(r.json()["properties"]["can_edit"])
        r = self.client.patch(self.gym_url, {"properties": {"name": "Renamed Gym"}}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.delete(self.gym_url).status_code, 204)


# stands in for routing.walking_metres in one test
def walk_through_a_wall(place, others, towards_place):
    # pretend routing server: walks are as the crow flies, except to the west stop, which is a long way round
    from api.transit_route import metres_between
    metres = []
    for other in others:
        if abs(other[0] - 53.35) < 0.00001 and abs(other[1] + 6.30) < 0.00001:
            metres.append(3000)
        else:
            metres.append(metres_between(place[0], place[1], other[0], other[1]))
    return metres


# ------------------------------------------------------------
# public transport directions
# ------------------------------------------------------------

@override_settings(CACHES=LOCMEM)
class TransitRouteTests(TestCase):
    # a made-up straight line going east with three stops about 1 km apart
    def setUp(self):
        # no routing server in the tests: walks stay as straight lines unless a test says otherwise
        patcher = mock.patch("api.routing.ask_osrm", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)
        track = MultiLineString(LineString((-6.30, 53.35), (-6.27, 53.35)), srid=4326)
        self.line = TransitLine.objects.create(name="Test Line", mode="luas", colour="#E4002B", route=track)
        TransitStop.objects.create(line=self.line, name="West", location=Point(-6.30, 53.35, srid=4326))
        TransitStop.objects.create(line=self.line, name="Middle", location=Point(-6.285, 53.35, srid=4326))
        TransitStop.objects.create(line=self.line, name="East", location=Point(-6.27, 53.35, srid=4326))
        self.gym = Gym.objects.create(name="East Gym", location=Point(-6.2695, 53.3505, srid=4326))
        self.client = APIClient()

    # asks the api for directions from a point to the test gym
    def get_route(self, lat, lng):
        return self.client.get("/api/gyms/" + str(self.gym.id) + "/transit_route/", {"lat": lat, "lng": lng})

    # checks: rides from the nearest stop to the stop by the gym
    def test_rides_from_the_nearest_stop_to_the_stop_by_the_gym(self):
        r = self.get_route(53.3505, -6.3005)
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["available"])
        self.assertFalse(data["walking_is_quicker"])
        legs = data["legs"]
        self.assertEqual([legs[0]["type"], legs[1]["type"], legs[2]["type"]], ["walk", "ride", "walk"])
        self.assertEqual(legs[1]["from"], "West")
        self.assertEqual(legs[1]["to"], "East")
        self.assertEqual(legs[1]["stops"], 2)
        self.assertEqual(legs[1]["line"], "Test Line")
        # the ride is cut out of the line, so it runs from the west stop to the east stop
        self.assertEqual(legs[1]["geometry"]["type"], "LineString")
        self.assertAlmostEqual(legs[1]["geometry"]["coordinates"][0][0], -6.30, places=4)
        self.assertAlmostEqual(legs[1]["geometry"]["coordinates"][-1][0], -6.27, places=4)

    # checks: counts stops the same going the other way
    def test_counts_stops_the_same_going_the_other_way(self):
        self.gym.location = Point(-6.3005, 53.3505, srid=4326)
        self.gym.save()
        data = self.get_route(53.3505, -6.2695).json()
        self.assertEqual(data["legs"][1]["from"], "East")
        self.assertEqual(data["legs"][1]["to"], "West")
        self.assertEqual(data["legs"][1]["stops"], 2)

    # checks: says walking is quicker when the gym is close
    def test_says_walking_is_quicker_when_the_gym_is_close(self):
        data = self.get_route(53.3507, -6.2700).json()
        self.assertTrue(data["walking_is_quicker"])

    # checks: no route without any lines
    def test_no_route_without_any_lines(self):
        self.line.delete()
        data = self.get_route(53.3505, -6.3005).json()
        self.assertFalse(data["available"])
        self.assertIn("walk_only_min", data)

    # checks: bad coordinates give a 400
    def test_bad_coordinates_give_a_400(self):
        r = self.get_route(200, "abc")
        self.assertEqual(r.status_code, 400)
        self.assertIn("lat", r.json()["details"])
        self.assertIn("lng", r.json()["details"])

    # checks: uses real walks to pick the stop
    def test_uses_real_walks_to_pick_the_stop(self):
        # the west stop is closest in a straight line, but the real walk there is 3 km, so get on at the middle one
        with mock.patch("api.routing.walking_metres", walk_through_a_wall):
            data = self.get_route(53.3505, -6.3005).json()
        self.assertEqual(data["legs"][1]["from"], "Middle")

    # checks: falls back to straight lines without the routing service
    def test_falls_back_to_straight_lines_without_the_routing_service(self):
        data = self.get_route(53.3505, -6.3005).json()
        self.assertFalse(data["real_walks"])
        self.assertEqual(data["legs"][1]["from"], "West")

    # adds a test bus route for the tests that need one
    def add_bus_going_north(self):
        # a bus from beside the east luas stop going north for about 3.3 km
        road = MultiLineString(LineString((-6.2698, 53.3502), (-6.2698, 53.38)), srid=4326)
        bus = TransitLine.objects.create(name="Bus 99 towards North", mode="bus", colour="#FDB913", route=road,
                                         wait_minutes=5, speed_kmh=15)
        TransitStop.objects.create(line=bus, name="Bus South", position=0, location=Point(-6.2698, 53.3502, srid=4326))
        TransitStop.objects.create(line=bus, name="Bus Middle", position=0.5, location=Point(-6.2698, 53.3651, srid=4326))
        TransitStop.objects.create(line=bus, name="Bus North", position=1, location=Point(-6.2698, 53.38, srid=4326))

    # checks: changes from the luas to a bus
    def test_changes_from_the_luas_to_a_bus(self):
        self.add_bus_going_north()
        self.gym.location = Point(-6.2695, 53.3805, srid=4326)
        self.gym.save()
        data = self.get_route(53.3505, -6.3005).json()
        self.assertTrue(data["available"])
        self.assertEqual(data["changes"], 1)
        types = []
        for leg in data["legs"]:
            types.append(leg["type"])
        self.assertEqual(types, ["walk", "ride", "walk", "ride", "walk"])
        self.assertEqual(data["legs"][1]["to"], "East")
        self.assertEqual(data["legs"][2]["to"], "Bus South")
        self.assertEqual(data["legs"][3]["line"], "Bus 99 towards North")
        self.assertEqual(data["legs"][3]["stops"], 2)
        self.assertEqual(data["legs"][3]["wait_minutes"], 5)

    # checks: buses only go one way
    def test_buses_only_go_one_way(self):
        # the bus goes north, so it can't take you south from the north end, and the luas is too far away
        self.add_bus_going_north()
        self.gym.location = Point(-6.2695, 53.3505, srid=4326)
        self.gym.save()
        data = self.get_route(53.3805, -6.2695).json()
        self.assertFalse(data["available"])

    # checks: bus routes are left out of the transit lists
    def test_bus_routes_are_left_out_of_the_transit_lists(self):
        self.add_bus_going_north()
        lines = self.client.get("/api/transit/lines/").json()["features"]
        self.assertEqual(len(lines), 1)
        buses = self.client.get("/api/transit/lines/", {"mode": "bus"}).json()["features"]
        self.assertEqual(len(buses), 1)
        stops = self.client.get("/api/transit/stops/").json()["features"]
        self.assertEqual(len(stops), 3)


# a made-up gtfs feed: one route, three buses on a weekday morning, three stops 1 km apart going north
FAKE_GTFS = {
    "feed_info.txt": "feed_publisher_name,feed_start_date,feed_end_date\nTest,20261204,20271204\n",
    "calendar.txt": ("service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
                     "wk,1,1,1,1,1,0,0,20261201,20271231\n"),
    "routes.txt": "route_id,agency_id,route_short_name,route_long_name,route_type\nr1,1,99,Test Route,3\n",
    "trips.txt": ("route_id,service_id,trip_id,trip_headsign,direction_id,shape_id\n"
                  "r1,wk,t1,Town,0,s1\nr1,wk,t2,Town,0,s1\nr1,wk,t3,Town,0,s1\n"),
    "stop_times.txt": ("trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
                       "t1,08:00:00,08:00:00,a,1\nt1,08:10:00,08:10:00,b,2\nt1,08:20:00,08:20:00,c,3\n"
                       "t2,09:00:00,09:00:00,a,1\nt2,09:10:00,09:10:00,b,2\nt2,09:20:00,09:20:00,c,3\n"
                       "t3,10:00:00,10:00:00,a,1\nt3,10:10:00,10:10:00,b,2\nt3,10:20:00,10:20:00,c,3\n"),
    "shapes.txt": ("shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence,shape_dist_traveled\n"
                   "s1,53.300,-6.25,1,0\ns1,53.309,-6.25,2,1001\ns1,53.318,-6.25,3,2002\n"),
    "stops.txt": ("stop_id,stop_code,stop_name,stop_lat,stop_lon\n"
                  "a,1,First Road,53.300,-6.2501\nb,2,Middle Road,53.309,-6.2501\nc,3,Last Road,53.318,-6.2501\n"),
}


# ------------------------------------------------------------
# bus timetable import
# ------------------------------------------------------------

class ImportBusTests(TestCase):
    # checks: imports a route with its stops wait and speed
    def test_imports_a_route_with_its_stops_wait_and_speed(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "feed.zip")
        with zipfile.ZipFile(path, "w") as z:
            for name in FAKE_GTFS:
                z.writestr(name, FAKE_GTFS[name])
        call_command("import_bus", path, stdout=open(os.devnull, "w"))

        line = TransitLine.objects.get(mode="bus")
        self.assertEqual(line.name, "Bus 99 towards Town")
        # 3 buses in the 12 hours from 7am is one every 240 min, so the wait is capped at 30
        self.assertEqual(line.wait_minutes, 30)
        # 2 km in 20 minutes
        self.assertAlmostEqual(line.speed_kmh, 6.0, places=1)
        stops = list(TransitStop.objects.filter(line=line).order_by("position"))
        self.assertEqual(stops[0].name, "First Road (stop 1)")
        self.assertEqual(stops[2].name, "Last Road (stop 3)")
        self.assertAlmostEqual(stops[0].position, 0)
        self.assertAlmostEqual(stops[1].position, 0.5, places=2)
        self.assertAlmostEqual(stops[2].position, 1)

        # importing again replaces the routes instead of adding them twice
        call_command("import_bus", path, stdout=open(os.devnull, "w"))
        self.assertEqual(TransitLine.objects.filter(mode="bus").count(), 1)


# ------------------------------------------------------------
# walking, cycling and driving directions
# ------------------------------------------------------------

@override_settings(CACHES=LOCMEM)
class RouteEndpointTests(TestCase):
    # /api/route/ passes the request on to our own routing server, which is pretended here
    URL = "/api/route/foot/?from_lat=53.34&from_lng=-6.26&to_lat=53.35&to_lng=-6.25"

    # checks: returns the route
    def test_returns_the_route(self):
        answer = {"code": "Ok", "routes": [{"distance": 1500.4, "duration": 1080.2,
                                           "geometry": {"type": "LineString", "coordinates": [[-6.26, 53.34], [-6.25, 53.35]]}}]}
        with mock.patch("api.routing.ask_osrm", return_value=answer) as ask:
            r = self.client.get(self.URL)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["metres"], 1500)
        self.assertEqual(r.json()["seconds"], 1080)
        self.assertEqual(ask.call_args[0][0], "foot")
        self.assertEqual(ask.call_args[0][2], [(53.34, -6.26), (53.35, -6.25)])

    # checks: routing server down gives a 503
    def test_routing_server_down_gives_a_503(self):
        with mock.patch("api.routing.ask_osrm", return_value=None):
            r = self.client.get(self.URL)
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()["code"], "service_unavailable")

    # checks: no route gives a 404
    def test_no_route_gives_a_404(self):
        with mock.patch("api.routing.ask_osrm", return_value={"code": "NoRoute"}):
            r = self.client.get(self.URL)
        self.assertEqual(r.status_code, 404)

    # checks: bad mode and bad coordinates
    def test_bad_mode_and_bad_coordinates(self):
        self.assertEqual(self.client.get("/api/route/plane/?from_lat=1&from_lng=1&to_lat=1&to_lng=1").status_code, 404)
        r = self.client.get("/api/route/car/?from_lat=95&from_lng=x&to_lat=53.3")
        self.assertEqual(r.status_code, 400)
        details = r.json()["details"]
        for name in ["from_lat", "from_lng", "to_lng"]:
            self.assertIn(name, details)


# ------------------------------------------------------------
# gyms within a travel time
# ------------------------------------------------------------

# pretend routing table: 10 minutes to the near gym, 20 to the middle one, and no way through to the island
def fake_table(mode, service, places, options=""):
    seconds = [0]
    metres = [0]
    for place in places[1:]:
        if abs(place[0] - 53.345) < 0.0001:
            seconds.append(600)
            metres.append(800)
        elif abs(place[0] - 53.35) < 0.0001:
            seconds.append(1200)
            metres.append(1500)
        else:
            seconds.append(None)
            metres.append(None)
    return {"code": "Ok", "durations": [seconds], "distances": [metres]}


@override_settings(CACHES=LOCMEM)
class ReachableTests(TestCase):
    URL = "/api/gyms/reachable/?lat=53.34&lng=-6.26"

    # runs before every test in this class
    def setUp(self):
        self.client = APIClient()
        Gym.objects.create(name="Near Gym", location=Point(-6.26, 53.345, srid=4326))
        Gym.objects.create(name="Middle Gym", location=Point(-6.26, 53.35, srid=4326))
        Gym.objects.create(name="Island Gym", location=Point(-6.26, 53.36, srid=4326))
        # about 40 km away, too far to reach in time even in a straight line
        Gym.objects.create(name="Far Gym", location=Point(-6.26, 53.70, srid=4326))

    # the names of the gyms in a response, in order
    def names(self, response):
        found = []
        for feature in response.json()["features"]:
            found.append(feature["properties"]["name"])
        return found

    # checks: only gyms inside the time come back, quickest first, with their time and distance
    def test_gyms_within_the_time_quickest_first(self):
        with mock.patch("api.routing.ask_osrm", side_effect=fake_table):
            r = self.client.get(self.URL + "&mode=foot&minutes=25")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.names(r), ["Near Gym", "Middle Gym"])
        first = r.json()["features"][0]["properties"]
        self.assertEqual(first["travel_seconds"], 600)
        self.assertEqual(first["travel_metres"], 800)

    # checks: a shorter time leaves out the slower gym
    def test_shorter_time_leaves_out_slower_gyms(self):
        with mock.patch("api.routing.ask_osrm", side_effect=fake_table):
            r = self.client.get(self.URL + "&mode=bike&minutes=15")
        self.assertEqual(self.names(r), ["Near Gym"])

    # checks: postgis rules out gyms too far away before the routing server is asked
    def test_far_gyms_are_not_sent_to_the_routing_server(self):
        with mock.patch("api.routing.ask_osrm", side_effect=fake_table) as asked:
            self.client.get(self.URL + "&mode=foot&minutes=30")
        places = asked.call_args[0][2]
        # the start plus near, middle and island, but not the far gym
        self.assertEqual(len(places), 4)

    # checks: the name filter works here too
    def test_name_filter_applies(self):
        with mock.patch("api.routing.ask_osrm", side_effect=fake_table):
            r = self.client.get(self.URL + "&mode=car&minutes=30&name=middle")
        self.assertEqual(self.names(r), ["Middle Gym"])

    # checks: a 503 when the routing server is down
    def test_routing_server_down_gives_a_503(self):
        with mock.patch("api.routing.ask_osrm", return_value=None):
            r = self.client.get(self.URL + "&mode=foot&minutes=15")
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()["code"], "service_unavailable")

    # checks: bad mode, minutes and missing coordinates give a 400
    def test_bad_values(self):
        bad = ["&mode=boat&minutes=15", "&mode=foot&minutes=0", "&mode=foot&minutes=61", "&mode=foot&minutes=ten"]
        for extra in bad:
            with self.subTest(extra=extra):
                r = self.client.get(self.URL + extra)
                self.assertEqual(r.status_code, 400)
                self.assertEqual(r.json()["code"], "validation_error")
        r = self.client.get("/api/gyms/reachable/?mode=foot")
        self.assertEqual(r.status_code, 400)

    # checks: walking takes public transport when that gets there sooner, or where you can't walk at all
    def test_walk_uses_public_transport_when_quicker(self):
        # pretend public transport: 12 min to the island, 14 to the middle gym (a 20 min walk)
        def fake_transit(start_lat, start_lng, gym_lat, gym_lng):
            if abs(gym_lat - 53.36) < 0.0001:
                return 12
            if abs(gym_lat - 53.35) < 0.0001:
                return 14
            return None
        with mock.patch("api.routing.ask_osrm", side_effect=fake_table), \
                mock.patch("api.views.transit_minutes", side_effect=fake_transit) as transit:
            r = self.client.get(self.URL + "&mode=foot&minutes=15")
        self.assertEqual(self.names(r), ["Near Gym", "Island Gym", "Middle Gym"])
        found = r.json()["features"]
        self.assertEqual(found[0]["properties"]["travel_by"], "foot")
        self.assertEqual(found[1]["properties"]["travel_by"], "transit")
        self.assertEqual(found[1]["properties"]["travel_seconds"], 720)
        self.assertIsNone(found[1]["properties"]["travel_metres"])
        # the near gym is a 10 min walk, so public transport isn't worked out for it
        self.assertEqual(transit.call_count, 2)

    # checks: cycling and driving never look at public transport
    def test_cycling_and_driving_skip_public_transport(self):
        for mode in ("bike", "car"):
            with mock.patch("api.routing.ask_osrm", side_effect=fake_table), \
                    mock.patch("api.views.transit_minutes") as transit:
                self.client.get(self.URL + "&mode=" + mode + "&minutes=30")
            self.assertEqual(transit.call_count, 0)
