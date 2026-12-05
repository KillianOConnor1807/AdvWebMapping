# ------------------------------------------------------------
# import bus command
# ------------------------------------------------------------

# python manage.py import_bus: loads dublin bus routes and stops from the transport for ireland gtfs feed
import csv
import io
import math
import os
import zipfile
from datetime import date, timedelta

from django.contrib.gis.geos import LineString, MultiLineString, Point
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from transit.models import TransitLine, TransitStop

# ------------------------------------------------------------
# settings
# ------------------------------------------------------------

# where the downloaded feed is kept
DEFAULT_FEED = os.path.join("data", "GTFS_Dublin_Bus.zip")
BUS_COLOUR = "#FDB913"           # dublin bus yellow
DAY_START = 7 * 3600             # buses between 7am and 7pm are counted to see how often they come
DAY_END = 19 * 3600
# the shortest and longest average wait we allow, in minutes
MIN_WAIT = 2
MAX_WAIT = 30
SIMPLIFY_DEGREES = 0.00002       # about 2 m, drops the extra points in the route shapes
# the column names in calendar.txt, in python's weekday order (monday = 0)
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


# ------------------------------------------------------------
# reading the feed
# ------------------------------------------------------------

# one file from the zip as rows of dicts (utf-8-sig skips the byte order mark some files start with)
def read_csv(feed, name):
    return csv.DictReader(io.TextIOWrapper(feed.open(name), encoding="utf-8-sig"))


# "08:15:30" -> seconds after midnight (gtfs times can go past 24:00 for late buses)
def to_seconds(text):
    parts = text.split(":")
    return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])


# flat-earth distance in metres, close enough over a few hundred metres
def metres_between(lat1, lng1, lat2, lng2):
    dy = (lat2 - lat1) * 111320
    dx = (lng2 - lng1) * 111320 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.sqrt(dx * dx + dy * dy)


# ------------------------------------------------------------
# which timetable to use
# ------------------------------------------------------------

# a wednesday at least a week into the feed, so it isn't a one-off holiday timetable
def typical_weekday(feed):
    for row in read_csv(feed, "feed_info.txt"):
        start = row["feed_start_date"]
        day = date(int(start[0:4]), int(start[4:6]), int(start[6:8])) + timedelta(days=7)
        # move forward to the next wednesday
        while day.weekday() != 2:
            day = day + timedelta(days=1)
        return day
    raise CommandError("feed_info.txt is empty")


# the service ids that run on one day: calendar.txt plus the exceptions in calendar_dates.txt
def services_on(feed, day):
    key = day.strftime("%Y%m%d")
    weekday = WEEKDAYS[day.weekday()]
    # the regular timetable
    running = set()
    for row in read_csv(feed, "calendar.txt"):
        if row[weekday] == "1" and row["start_date"] <= key <= row["end_date"]:
            running.add(row["service_id"])
    # then the one-off changes: 1 adds a service that day, 2 removes it
    if "calendar_dates.txt" in feed.namelist():
        for row in read_csv(feed, "calendar_dates.txt"):
            if row["date"] == key:
                if row["exception_type"] == "1":
                    running.add(row["service_id"])
                else:
                    running.discard(row["service_id"])
    return running


# the key with the highest count in a dict
def most_common(counts):
    best = None
    for item in counts:
        if best is None or counts[item] > counts[best]:
            best = item
    return best


# ------------------------------------------------------------
# where each stop is along its route
# ------------------------------------------------------------

# walk along the shape in order and match each stop to the nearest point after the last one,
# so routes that loop back on themselves still get the stops in the right order
# postgis measures fractions along a line in degrees, so the positions are worked out the same way
def stop_positions(stops, shape):
    # running total of the distance along the shape, in degrees
    flat = [0]
    for i in range(1, len(shape)):
        dlat = shape[i][0] - shape[i - 1][0]
        dlng = shape[i][1] - shape[i - 1][1]
        flat.append(flat[-1] + math.sqrt(dlat * dlat + dlng * dlng))
    total = flat[-1]
    positions = []
    index = 0
    previous = None
    for stop in stops:
        # only look a little further ahead than the gap from the previous stop, so a loop isn't skipped
        if previous is None:
            gap = 1000
        else:
            gap = metres_between(previous[0], previous[1], stop[0], stop[1])
        # shape[i][2] is the distance travelled in metres from the feed
        reach = shape[index][2] + gap * 3 + 500
        best_index = index
        best_m = None
        i = index
        while i < len(shape) and shape[i][2] <= reach:
            m = metres_between(stop[0], stop[1], shape[i][0], shape[i][1])
            if best_m is None or m < best_m:
                best_m = m
                best_index = i
            i += 1
        # nothing close in the stretch just ahead, so look along the rest of the route
        if best_m is None or best_m > 150:
            i = index
            while i < len(shape):
                m = metres_between(stop[0], stop[1], shape[i][0], shape[i][1])
                if best_m is None or m < best_m:
                    best_m = m
                    best_index = i
                i += 1
        # the next stop's search starts from here
        index = best_index
        previous = stop
        # the stop's position as a fraction of the whole route
        if total > 0:
            positions.append(flat[index] / total)
        else:
            positions.append(0)
    return positions


# ------------------------------------------------------------
# the command
# ------------------------------------------------------------

# the command itself
class Command(BaseCommand):
    # the description shown by python manage.py help import_bus
    help = "Load Dublin Bus routes and stops from the Transport for Ireland GTFS zip"

    # an optional path to a different feed zip
    def add_arguments(self, parser):
        parser.add_argument("feed", nargs="?", default=DEFAULT_FEED, help="path to GTFS_Dublin_Bus.zip")

    # opens the zip and imports it
    def handle(self, *args, feed=DEFAULT_FEED, **options):
        if not os.path.exists(feed):
            raise CommandError("No GTFS feed at " + feed)
        with zipfile.ZipFile(feed) as z:
            self.import_feed(z)

    # all in one transaction, so a failure part way through leaves the old bus routes in place
    @transaction.atomic
    def import_feed(self, feed):
        day = typical_weekday(feed)
        running = services_on(feed, day)
        self.stdout.write("Using the timetable for " + day.isoformat())

        # ------------------------------------------------------------
        # routes and trips
        # ------------------------------------------------------------

        # route id -> route number, e.g. 39a
        names = {}
        for row in read_csv(feed, "routes.txt"):
            names[row["route_id"]] = row["route_short_name"]

        # group trips by route number and direction, and count how often each shape is used
        groups = {}
        trip_group = {}
        for row in read_csv(feed, "trips.txt"):
            key = (names[row["route_id"]], row["direction_id"])
            if key not in groups:
                groups[key] = {"shapes": {}, "trips": {}, "headsigns": {}, "weekday_trips": set()}
            g = groups[key]
            shape = row["shape_id"]
            # how often each shape is used, and one trip that uses it
            g["shapes"][shape] = g["shapes"].get(shape, 0) + 1
            if shape not in g["trips"]:
                g["trips"][shape] = row["trip_id"]
            # how often each destination sign is shown on each shape
            sign = (shape, row["trip_headsign"])
            g["headsigns"][sign] = g["headsigns"].get(sign, 0) + 1
            # trips that run on the chosen weekday
            if row["service_id"] in running:
                g["weekday_trips"].add(row["trip_id"])
                trip_group[row["trip_id"]] = (key, shape)

        # one trip on the most used shape stands for each route and direction
        sample_trips = {}
        for key in groups:
            g = groups[key]
            g["shape"] = most_common(g["shapes"])
            g["trip"] = g["trips"][g["shape"]]
            sample_trips[g["trip"]] = key

        # ------------------------------------------------------------
        # stop times
        # ------------------------------------------------------------

        # one pass over stop_times: the stops of each sample trip, and when every weekday trip starts and ends
        sample_stops = {}
        first_departure = {}
        last_arrival = {}
        for row in read_csv(feed, "stop_times.txt"):
            trip = row["trip_id"]
            sequence = int(row["stop_sequence"])
            if trip in sample_trips:
                if trip not in sample_stops:
                    sample_stops[trip] = []
                sample_stops[trip].append((sequence, row["stop_id"], to_seconds(row["arrival_time"]),
                                           to_seconds(row["departure_time"])))
            # the first and last stop of every weekday trip, by stop sequence
            if trip in trip_group:
                if trip not in first_departure or sequence < first_departure[trip][0]:
                    first_departure[trip] = (sequence, to_seconds(row["departure_time"]))
                if trip not in last_arrival or sequence > last_arrival[trip][0]:
                    last_arrival[trip] = (sequence, to_seconds(row["arrival_time"]))

        # ------------------------------------------------------------
        # route shapes and stops
        # ------------------------------------------------------------

        # only the shapes we picked
        shape_ids = set()
        for key in groups:
            shape_ids.add(groups[key]["shape"])
        shapes = {}
        for row in read_csv(feed, "shapes.txt"):
            if row["shape_id"] in shape_ids:
                if row["shape_id"] not in shapes:
                    shapes[row["shape_id"]] = []
                shapes[row["shape_id"]].append((int(row["shape_pt_sequence"]), float(row["shape_pt_lat"]),
                                                float(row["shape_pt_lon"]), float(row["shape_dist_traveled"] or 0)))

        # every stop by its id
        stops = {}
        for row in read_csv(feed, "stops.txt"):
            stops[row["stop_id"]] = row

        # ------------------------------------------------------------
        # saving the routes
        # ------------------------------------------------------------

        # start fresh: the old bus routes and their stops go
        deleted, _ = TransitLine.objects.filter(mode="bus").delete()
        if deleted:
            self.stdout.write("Removed the old bus routes")

        made = 0
        skipped = 0
        stop_rows = []
        for key in sorted(groups):
            g = groups[key]
            # how many buses leave between 7am and 7pm on a weekday; routes with none (night buses) are left out
            # the typical journey time is the middle one of the daytime trips on the main shape
            count = 0
            durations = []
            for trip in g["weekday_trips"]:
                if trip in first_departure:
                    leaves = first_departure[trip][1]
                    if DAY_START <= leaves < DAY_END:
                        count += 1
                        if trip_group[trip][1] == g["shape"]:
                            durations.append(last_arrival[trip][1] - leaves)
            if count == 0 or g["shape"] not in shapes or g["trip"] not in sample_stops:
                skipped += 1
                continue
            # minutes between buses, and the average wait is half that
            headway = (DAY_END - DAY_START) / 60 / count
            wait = min(MAX_WAIT, max(MIN_WAIT, headway / 2))

            # the shape's points in order as (lat, lng, metres travelled)
            shape = []
            for point in sorted(shapes[g["shape"]]):
                shape.append((point[1], point[2], point[3]))
            trip_stops = sorted(sample_stops[g["trip"]])
            # the middle daytime journey time, or the sample trip's if there were none on the main shape
            if durations:
                durations.sort()
                minutes = durations[len(durations) // 2] / 60
            else:
                minutes = (trip_stops[-1][2] - trip_stops[0][3]) / 60
            # average speed in km/h over the whole route
            speed = None
            if minutes > 0 and shape[-1][2] > 0:
                speed = round(shape[-1][2] / 1000 / (minutes / 60), 1)

            # geodjango wants (lng, lat), simplified to drop points that don't change the shape
            coords = []
            for point in shape:
                coords.append((point[1], point[0]))
            line_shape = LineString(coords, srid=4326).simplify(SIMPLIFY_DEGREES)

            # name the route after its most common destination sign, e.g. "bus 39a towards ongar"
            sign = None
            sign_count = 0
            for item in g["headsigns"]:
                if item[0] == g["shape"] and g["headsigns"][item] > sign_count:
                    sign = item[1]
                    sign_count = g["headsigns"][item]
            name = "Bus " + key[0] + " towards " + (sign or "terminus")
            # two directions with the same sign get the direction added to keep names unique
            if TransitLine.objects.filter(name=name).exists():
                name = name + " (" + key[1] + ")"

            line = TransitLine.objects.create(
                name=name[:100], mode="bus", colour=BUS_COLOUR, route=MultiLineString(line_shape, srid=4326),
                wait_minutes=round(wait, 1), speed_kmh=speed,
            )
            made += 1

            # the route's stops, with their position along it
            places = []
            for item in trip_stops:
                row = stops[item[1]]
                places.append((float(row["stop_lat"]), float(row["stop_lon"])))
            positions = stop_positions(places, shape)
            seen = set()
            for i in range(len(trip_stops)):
                row = stops[trip_stops[i][1]]
                stop_name = (row["stop_name"] + " (stop " + (row["stop_code"] or row["stop_id"]) + ")")[:100]
                # a route that passes the same stop twice only keeps it once
                if stop_name in seen:
                    continue
                seen.add(stop_name)
                stop_rows.append(TransitStop(
                    line=line, name=stop_name, position=positions[i],
                    location=Point(places[i][1], places[i][0], srid=4326),
                ))

        # save all the stops in a few big inserts rather than thousands of small ones
        TransitStop.objects.bulk_create(stop_rows, batch_size=2000)
        self.stdout.write(self.style.SUCCESS(
            "Done: " + str(made) + " bus routes, " + str(len(stop_rows)) + " stops (" + str(skipped)
            + " left out with no weekday daytime buses)"))
