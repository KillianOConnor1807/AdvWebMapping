#!/bin/sh
# ------------------------------------------------------------
# routing server start-up
# ------------------------------------------------------------

# runs our own osrm routing server for one travel mode (foot, bicycle or car) from data/osm/dublin.osm.pbf.
# the first time it starts it turns the map data into a routing graph (a minute or two), after that it just serves.
# stop at the first command that fails
set -e

# which travel mode this container serves, and where its graph is kept
PROFILE="${PROFILE:?set PROFILE to foot, bicycle or car}"
DIR="/data/$PROFILE"
GRAPH="$DIR/dublin.osrm"

# without the map data there's nothing to route on; wait quietly instead of restarting over and over
# (the app falls back to straight lines for walks until this is set up)
if [ ! -f /data/dublin.osm.pbf ]; then
    echo "No data/osm/dublin.osm.pbf found, see the README for how to make it, then restart this container"
    exec sleep infinity
fi

# ------------------------------------------------------------
# building the routing graph
# ------------------------------------------------------------

# only the first time: the .done file marks a finished build
if [ ! -f "$GRAPH.done" ]; then
    echo "Building the $PROFILE routing graph..."
    mkdir -p "$DIR"
    cp /data/dublin.osm.pbf "$DIR/dublin.osm.pbf"
    # turn the roads and paths into a graph, using the profile's rules for what can be walked, cycled or driven
    osrm-extract -p "/opt/$PROFILE.lua" "$DIR/dublin.osm.pbf"
    # split the graph into cells and work out travel times inside each, so routes are found quickly
    osrm-partition "$GRAPH"
    osrm-customize "$GRAPH"
    # the copy of the map isn't needed any more
    rm "$DIR/dublin.osm.pbf"
    touch "$GRAPH.done"
fi

# ------------------------------------------------------------
# serving routes
# ------------------------------------------------------------

echo "Serving $PROFILE routes"
# answer route and table requests on port 5000, allowing tables of up to 2000 places
exec osrm-routed --algorithm mld --max-table-size 2000 "$GRAPH"
