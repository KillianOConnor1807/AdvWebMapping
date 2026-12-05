# ------------------------------------------------------------
# web container image
# ------------------------------------------------------------

# small official python image
FROM python:3.12-slim

# don't write .pyc files, print logs straight away, and collect static files outside the code folder
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STATIC_ROOT=/static

WORKDIR /app

# ------------------------------------------------------------
# system packages
# ------------------------------------------------------------

# gdal, geos and proj are the gis libraries geodjango needs
RUN apt-get update \
    && apt-get install --yes --no-install-recommends \
        binutils \
        gdal-bin \
        libgdal-dev \
        libgeos-dev \
        libproj-dev \
        gdal-data \
        python3-gdal \
    && rm -rf /var/lib/apt/lists/*

# ------------------------------------------------------------
# python packages and code
# ------------------------------------------------------------

# requirements first, so docker can reuse this layer when only the code changes
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# ------------------------------------------------------------
# start-up
# ------------------------------------------------------------

EXPOSE 8000
# run migrations, collect static files and seed data before the server starts
# (run via sh so it works on bind mounts without +x)
ENTRYPOINT ["sh", "/app/entrypoint.sh"]
# production wsgi server; the dev compose file swaps this for runserver
CMD ["gunicorn", "european_mapping.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--access-logfile", "-"]
