#!/bin/sh
# ------------------------------------------------------------
# web container start-up
# ------------------------------------------------------------

# brings the database schema up to date, collects static files,
# loads seed data into any empty tables, then hands over to the container's command
# stop at the first command that fails
set -e

echo "Applying database migrations..."
python manage.py migrate --noinput
# the table the rate limiter uses to count requests
python manage.py createcachetable

echo "Collecting static files..."
python manage.py collectstatic --noinput --verbosity 0

# fill any empty tables unless SEED_DATA is set to false
if [ "${SEED_DATA:-true}" = "true" ]; then
    echo "Checking seed data..."
    python manage.py seed
fi

# run gunicorn (or the dev server) in place of this script
exec "$@"
