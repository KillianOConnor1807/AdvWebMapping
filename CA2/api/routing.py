# ------------------------------------------------------------
# routing server client
# ------------------------------------------------------------

# talks to our own osrm routing servers (the routing-foot, routing-bike and routing-car containers)
import json
import urllib.error
import urllib.request

from django.conf import settings

# give up on the routing server after this many seconds
TIMEOUT_S = 5


# ------------------------------------------------------------
# asking the server
# ------------------------------------------------------------

# places is a list of (lat, lng); returns osrm's answer as a dict, or none if the server can't be reached
def ask_osrm(mode, service, places, options=""):
    # osrm wants lng,lat pairs joined with semicolons
    parts = []
    for place in places:
        parts.append("%.6f,%.6f" % (place[1], place[0]))
    # e.g. http://routing-foot:5000/route/v1/foot/-6.26,53.34;-6.25,53.35?overview=full
    url = settings.ROUTING_URLS[mode] + "/" + service + "/v1/" + mode + "/" + ";".join(parts)
    if options:
        url = url + "?" + options
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_S) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        # osrm answers "no route" and similar with a 400 and a json body that says why
        try:
            return json.load(error)
        except ValueError:
            return None
    # server down, timed out, or sent back something that isn't json
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------
# routes and walking distances
# ------------------------------------------------------------

# the real route between two places as {"metres", "seconds", "geometry"}, or none
def route(mode, from_lat, from_lng, to_lat, to_lng):
    data = ask_osrm(mode, "route", [(from_lat, from_lng), (to_lat, to_lng)], "overview=full&geometries=geojson")
    if data is None or data.get("code") != "Ok" or not data.get("routes"):
        return None
    found = data["routes"][0]
    return {"metres": found["distance"], "seconds": found["duration"], "geometry": found["geometry"]}


# real walking distances between one place and many others in one request (osrm's table service).
# returns a list with one distance per other place (none where there's no way through), or none if it failed
def walking_metres(place, others, towards_place):
    if not others:
        return []
    # the place goes first, so it's row or column 0 of the table
    places = [place]
    for other in others:
        places.append(other)
    # towards the place: every other place to it; otherwise from it to every other place
    if towards_place:
        options = "destinations=0&annotations=distance"
    else:
        options = "sources=0&annotations=distance"
    data = ask_osrm("foot", "table", places, options)
    if data is None or data.get("code") != "Ok":
        return None
    # read the one row or column we asked for, skipping the place itself
    metres = []
    for i in range(1, len(places)):
        if towards_place:
            metres.append(data["distances"][i][0])
        else:
            metres.append(data["distances"][0][i])
    return metres


# real travel times from one place to many others in one request (osrm's table service), for one travel mode.
# returns a list with {"seconds", "metres"} for each other place (none where there's no way through),
# or none if the routing server couldn't be reached
def travel_times(mode, place, others):
    if not others:
        return []
    # the place goes first, so it's row 0 of the table
    places = [place]
    for other in others:
        places.append(other)
    data = ask_osrm(mode, "table", places, "sources=0&annotations=duration,distance")
    if data is None or data.get("code") != "Ok":
        return None
    # read row 0, skipping the place itself
    times = []
    for i in range(1, len(places)):
        seconds = data["durations"][0][i]
        if seconds is None:
            times.append(None)
        else:
            times.append({"seconds": seconds, "metres": data["distances"][0][i]})
    return times
