# ------------------------------------------------------------
# public transport routing
# ------------------------------------------------------------

# finds the quickest bus, luas or dart journey to a gym: walk to a stop, ride, change once if it helps, walk to the gym
import json
import math

from django.db import connection, transaction

from . import routing

# ------------------------------------------------------------
# settings
# ------------------------------------------------------------

WALK_M_PER_MIN = 5000 / 60                             # walking at 5 km/h
RIDE_KMH = {"luas": 20, "dart": 35, "bus": 15}         # average speed with stops, if the line has none of its own
WAIT_MIN = {"luas": 4, "dart": 7, "bus": 10}           # average wait, if the line has none of its own
ON_BRANCH_M = 30                                       # a luas or dart stop this close to a branch is on it
MAX_WALK_M = 2000                                      # furthest walk to the first stop or from the last one
MAX_CHANGE_M = 400                                     # furthest walk when changing between two stops
BOX_DEGREES = 0.03                                     # a box a bit bigger than max_walk_m around a point in dublin
MAX_TABLE = 1999                                       # most stops the routing server measures in one go

# ------------------------------------------------------------
# database queries
# ------------------------------------------------------------

# every stop on the lines that pass within walking distance of the start or the gym, with its place along the line
# (the && box check lets the spatial index throw out far away stops before the exact distance check)
STOPS_SQL = """
    WITH places AS (
             SELECT ST_SetSRID(ST_MakePoint(%s, %s), 4326) AS start, ST_SetSRID(ST_MakePoint(%s, %s), 4326) AS gym
         ),
         near_lines AS MATERIALIZED (
             SELECT DISTINCT s.line_id FROM transit_transitstop s, places p
             WHERE (s.location && ST_Expand(p.start, %s) AND ST_DWithin(s.location::geography, p.start::geography, %s))
                OR (s.location && ST_Expand(p.gym, %s) AND ST_DWithin(s.location::geography, p.gym::geography, %s))
         ),
         branches AS MATERIALIZED (
             SELECT l.id, b.path[1] AS branch, b.geom, ST_Length(b.geom::geography) AS metres
             FROM transit_transitline l
             CROSS JOIN LATERAL ST_Dump(l.route) AS b
             WHERE l.id IN (SELECT line_id FROM near_lines)
         )
    SELECT s.name, l.id, l.name, l.mode, l.colour, l.wait_minutes, l.speed_kmh, br.branch,
           ST_Y(s.location), ST_X(s.location),
           COALESCE(s.position, ST_LineLocatePoint(br.geom, s.location)),
           br.metres,
           ST_Distance(s.location::geography, p.start::geography),
           ST_Distance(s.location::geography, p.gym::geography)
    FROM transit_transitstop s
    JOIN transit_transitline l ON l.id = s.line_id
    JOIN branches br ON br.id = s.line_id
    CROSS JOIN places p
    WHERE CASE WHEN s.position IS NOT NULL THEN TRUE
               ELSE ST_DWithin(s.location::geography, br.geom::geography, %s) END
"""

# the exact stretch of route between two stops, cut out of the line
RIDE_SHAPE_SQL = """
    SELECT ST_AsGeoJSON(ST_LineSubstring(b.geom, %s, %s), 6)
    FROM transit_transitline l
    CROSS JOIN LATERAL ST_Dump(l.route) AS b
    WHERE l.id = %s AND b.path[1] = %s
"""

# ------------------------------------------------------------
# small helpers
# ------------------------------------------------------------


# straight-line metres between two points
def metres_between(lat1, lng1, lat2, lng2):
    # flat-earth distance, close enough over a few hundred metres
    # (a degree of latitude is about 111 km, a degree of longitude shrinks towards the poles)
    dy = (lat2 - lat1) * 111320
    dx = (lng2 - lng1) * 111320 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.sqrt(dx * dx + dy * dy)


# sort key: how far along its line a stop is
def by_position(stop):
    return stop["along_m"]


# turns the database rows into one dict per stop, filling in default waits and speeds
def read_stops(rows):
    stops = []
    for row in rows:
        mode = row[3]
        wait = row[5]
        if wait is None:
            wait = WAIT_MIN[mode]
        speed = row[6]
        if speed is None:
            speed = RIDE_KMH[mode]
        # speed is stored in km/h but used in metres per minute
        stops.append({
            "i": len(stops), "name": row[0], "line": row[1], "line_name": row[2], "mode": mode,
            "colour": row[4], "wait": wait, "speed": speed * 1000 / 60, "branch": row[7],
            "lat": row[8], "lng": row[9], "fraction": row[10], "along_m": row[10] * row[11],
            "from_start": row[12], "to_gym": row[13],
            # buses only go one way along their route; luas and dart lines are drawn once for both ways
            "two_way": mode != "bus",
        })
    return stops


# ------------------------------------------------------------
# one-line search
# ------------------------------------------------------------

# the stops in the order you pass them
def travel_orders(branch_stops):
    # the stops in the order you pass them, for each way the line runs (1 = along the line, -1 = back)
    orders = [(1, branch_stops)]
    if branch_stops[0]["two_way"]:
        backwards = list(branch_stops)
        backwards.reverse()
        orders.append((-1, backwards))
    return orders


# the quickest way to reach each stop by walking from the start and riding one line.
# one sweep along each line keeps the best stop to have got on at so far
def first_rides(branches):
    first = {}
    for key in branches:
        for way, ordered in travel_orders(branches[key]):
            # best = (minutes to get on here minus the ride so far, the stop you got on at)
            best = None
            for stop in ordered:
                # distance along the line, negative when travelling backwards so it still grows
                x = stop["along_m"] * way
                # riding here from the best stop so far: is it the quickest way to reach this stop?
                if best is not None:
                    minutes = x / stop["speed"] + best[0]
                    if stop["i"] not in first or minutes < first[stop["i"]]["minutes"]:
                        first[stop["i"]] = {"minutes": minutes, "board": best[1], "alight": stop}
                # could you walk here from the start and get on? then it might be a better place to board
                if stop["from_start"] <= MAX_WALK_M:
                    value = stop["from_start"] / WALK_M_PER_MIN + stop["wait"] - x / stop["speed"]
                    if best is None or value < best[0]:
                        best = (value, stop)
    return first


# the quickest way from standing at each stop to the gym: wait, ride one line, walk.
# the same sweep as first_rides but backwards, keeping the best stop to get off at
def last_rides(branches):
    last = {}
    for key in branches:
        for way, ordered in travel_orders(branches[key]):
            # best = (minutes from getting off to the gym plus the ride so far, the stop you get off at)
            best = None
            # walk the stops from the far end back
            i = len(ordered) - 1
            while i >= 0:
                stop = ordered[i]
                x = stop["along_m"] * way
                # getting on here and riding to the best stop to get off at
                if best is not None:
                    minutes = stop["wait"] + best[0] - x / stop["speed"]
                    if stop["i"] not in last or minutes < last[stop["i"]]["minutes"]:
                        last[stop["i"]] = {"minutes": minutes, "board": stop, "alight": best[1]}
                # could you get off here and walk to the gym? then it might be a better place to get off
                if stop["to_gym"] <= MAX_WALK_M:
                    value = x / stop["speed"] + stop["to_gym"] / WALK_M_PER_MIN
                    if best is None or value < best[0]:
                        best = (value, stop)
                i -= 1
    return last


# which 400 m square of a grid a stop is in, so stops near each other can be found quickly
def grid_cell(stop):
    y = int(stop["lat"] * 111320 // MAX_CHANGE_M)
    x = int(stop["lng"] * 111320 * math.cos(math.radians(stop["lat"])) // MAX_CHANGE_M)
    return (x, y)


# ------------------------------------------------------------
# real walking distances
# ------------------------------------------------------------

# swap the straight-line distances to and from the stops for real walking distances along streets and paths,
# measured by our routing server in one request for each end. returns false if it couldn't be reached
def use_real_walks(stops, start_lat, start_lng, gym_lat, gym_lng):
    worked = True
    # (the stop field to update, the place at that end, whether the walk goes towards the place)
    ends = [("from_start", (start_lat, start_lng), False), ("to_gym", (gym_lat, gym_lng), True)]
    for end in ends:
        field = end[0]
        # each stop location only once, as several lines often share a stop
        places = []
        index = {}
        for stop in stops:
            if stop[field] <= MAX_WALK_M:
                key = (round(stop["lat"], 6), round(stop["lng"], 6))
                if key not in index:
                    index[key] = len(places)
                    places.append((stop["lat"], stop["lng"]))
        # one table request for every stop at this end, if there aren't too many for the server
        metres = None
        if len(places) <= MAX_TABLE:
            metres = routing.walking_metres(end[1], places, end[2])
        # server down: keep the straight-line distances for this end
        if metres is None:
            worked = False
            continue
        # put each real distance back on every stop at that spot
        for stop in stops:
            if stop[field] <= MAX_WALK_M:
                real = metres[index[(round(stop["lat"], 6), round(stop["lng"], 6))]]
                if real is None:
                    stop[field] = math.inf      # no way to walk there, e.g. a stop on a motorway
                else:
                    stop[field] = real
    return worked


# ------------------------------------------------------------
# putting the journey together
# ------------------------------------------------------------

# the quickest whole journey, with one ride or with one change between two lines
def quickest_journey(stops, first, last):
    best = None
    # one ride: the stop you get off at is close enough to walk to the gym
    for i in first:
        stop = stops[i]
        if stop["to_gym"] <= MAX_WALK_M:
            total = first[i]["minutes"] + stop["to_gym"] / WALK_M_PER_MIN
            if best is None or total < best["total"]:
                best = {"total": total, "rides": [first[i]]}

    # one change: get off one line and walk a short way to a stop on a different line
    # put every stop you could finish from into its grid square
    cells = {}
    for i in last:
        cell = grid_cell(stops[i])
        if cell not in cells:
            cells[cell] = []
        cells[cell].append(i)
    # for every stop you could reach on the first line, look at stops in its own and the 8 squares around it
    for i in first:
        stop = stops[i]
        cell = grid_cell(stop)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                nearby = cells.get((cell[0] + dx, cell[1] + dy), [])
                for j in nearby:
                    other = stops[j]
                    # changing to the same line makes no sense
                    if other["line"] == stop["line"]:
                        continue
                    metres = metres_between(stop["lat"], stop["lng"], other["lat"], other["lng"])
                    if metres > MAX_CHANGE_M:
                        continue
                    total = first[i]["minutes"] + metres / WALK_M_PER_MIN + last[j]["minutes"]
                    if best is None or total < best["total"]:
                        best = {"total": total, "rides": [first[i], last[j]]}
    return best


# ------------------------------------------------------------
# journey legs
# ------------------------------------------------------------

# the walk along real streets and paths, or a straight line if the routing server can't be reached
def walk_leg(from_name, to_name, from_lat, from_lng, to_lat, to_lng):
    found = routing.route("foot", from_lat, from_lng, to_lat, to_lng)
    if found is not None:
        metres = found["metres"]
        geometry = found["geometry"]
    else:
        metres = metres_between(from_lat, from_lng, to_lat, to_lng)
        geometry = {"type": "LineString", "coordinates": [[from_lng, from_lat], [to_lng, to_lat]]}
    return {
        "type": "walk", "from": from_name, "to": to_name, "real": found is not None,
        "metres": round(metres), "minutes": round(metres / WALK_M_PER_MIN, 1), "geometry": geometry,
    }


# one ride on one line, with the number of stops, the wait and the exact shape of the route between the stops
def ride_leg(ride, branches, cursor):
    board = ride["board"]
    alight = ride["alight"]
    low = min(board["fraction"], alight["fraction"])
    high = max(board["fraction"], alight["fraction"])
    # stops passed on the way, counting the one you get off at
    stops_ridden = 0
    for stop in branches[(board["line"], board["branch"])]:
        if board["fraction"] < alight["fraction"]:
            if low < stop["fraction"] <= high:
                stops_ridden += 1
        else:
            if low <= stop["fraction"] < high:
                stops_ridden += 1
    # cut the stretch of line between the two stops out in the database
    cursor.execute(RIDE_SHAPE_SQL, [low, high, board["line"], board["branch"]])
    metres = abs(alight["along_m"] - board["along_m"])
    return {
        "type": "ride", "from": board["name"], "to": alight["name"], "line": board["line_name"],
        "mode": board["mode"], "colour": board["colour"], "stops": stops_ridden,
        "wait_minutes": round(board["wait"], 1), "metres": round(metres),
        "minutes": round(metres / board["speed"], 1), "geometry": json.loads(cursor.fetchone()[0]),
    }


# ------------------------------------------------------------
# the whole search
# ------------------------------------------------------------

# finds the quickest journey between two points: returns the journey (or none if there isn't one),
# the stops grouped by line branch, and whether the walks were measured along real streets
def plan_journey(start_lat, start_lng, gym_lat, gym_lng):
    # postgres guesses this query is far slower than it is and spends longer compiling it (jit) than running it,
    # so jit is switched off for this one transaction
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL jit = off")
        cursor.execute(STOPS_SQL, [start_lng, start_lat, gym_lng, gym_lat, BOX_DEGREES, MAX_WALK_M,
                                   BOX_DEGREES, MAX_WALK_M, ON_BRANCH_M])
        stops = read_stops(cursor.fetchall())
    # swap straight-line walks for real ones where the routing server is up
    real_walks = use_real_walks(stops, start_lat, start_lng, gym_lat, gym_lng)

    # a ride only goes between stops on the same branch, so group them that way, in order along the line
    branches = {}
    for stop in stops:
        key = (stop["line"], stop["branch"])
        if key not in branches:
            branches[key] = []
        branches[key].append(stop)
    for key in branches:
        branches[key].sort(key=by_position)
    best = quickest_journey(stops, first_rides(branches), last_rides(branches))
    return best, branches, real_walks


# just the minutes the quickest public transport journey takes (waits included), or none if there isn't one.
# used by the travel time search, which only needs the time and not the route on the map
def transit_minutes(start_lat, start_lng, gym_lat, gym_lng):
    best, branches, real_walks = plan_journey(start_lat, start_lng, gym_lat, gym_lng)
    if best is None:
        return None
    return best["total"]


# the answer for /api/gyms/{id}/transit_route/: the legs of the quickest journey, or available false if none
def quickest_transit_route(start_lat, start_lng, gym_name, gym_lat, gym_lng):
    best, branches, real_walks = plan_journey(start_lat, start_lng, gym_lat, gym_lng)

    # walking the whole way, to compare against
    walk_only = walk_leg("your start", gym_name, start_lat, start_lng, gym_lat, gym_lng)
    if best is None:
        return {"available": False, "walk_only_min": round(walk_only["minutes"])}

    # build the legs: walk, ride, (walk, ride,) walk
    rides = best["rides"]
    board = rides[0]["board"]
    alight = rides[-1]["alight"]
    with connection.cursor() as cursor:
        legs = [
            walk_leg("your start", board["name"], start_lat, start_lng, board["lat"], board["lng"]),
            ride_leg(rides[0], branches, cursor),
        ]
        # with a change: walk from the first line's stop to the second line's, then ride again
        if len(rides) == 2:
            off = rides[0]["alight"]
            on = rides[1]["board"]
            legs.append(walk_leg(off["name"], on["name"], off["lat"], off["lng"], on["lat"], on["lng"]))
            legs.append(ride_leg(rides[1], branches, cursor))
        legs.append(walk_leg(alight["name"], gym_name, alight["lat"], alight["lng"], gym_lat, gym_lng))

    # add the journey up again from its legs, now that every walk is measured along the streets
    total = 0
    for leg in legs:
        total += leg["minutes"]
        if leg["type"] == "ride":
            total += leg["wait_minutes"]
        elif not leg["real"]:
            real_walks = False
    return {
        "available": True,
        "total_min": round(total),
        "walk_only_min": round(walk_only["minutes"]),
        "walking_is_quicker": walk_only["minutes"] <= total,
        "changes": len(rides) - 1,
        "real_walks": real_walks,
        "legs": legs,
    }
