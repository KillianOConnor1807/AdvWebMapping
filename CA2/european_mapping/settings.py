# ------------------------------------------------------------
# django settings
# ------------------------------------------------------------

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

# the project folder (the one with manage.py)
BASE_DIR = Path(__file__).resolve().parent.parent


# reads a comma-separated environment variable into a list, e.g. "a.com, b.com" -> ["a.com", "b.com"]
def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


# ------------------------------------------------------------
# environment-based configuration
# ------------------------------------------------------------

# values come from .env via compose
# off unless explicitly turned on (dev compose file)
DEBUG = os.environ.get("DEBUG", "False") == "True"
SECRET_KEY = os.environ.get("SECRET_KEY")
# refuse to start in production without a real secret key
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("SECRET_KEY must be set when DEBUG is off")
    # local development only
    SECRET_KEY = "django-insecure-development-only-key"
# the domain names the site answers to
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
# e.g. https://gyms.example.com behind a proxy
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")
USE_HTTPS = os.environ.get("USE_HTTPS", "False") == "True"

# our own osrm routing servers, one per travel mode (see the routing-* services in compose.yaml)
ROUTING_URLS = {
    "foot": os.environ.get("ROUTING_FOOT_URL", "http://routing-foot:5000"),
    "bike": os.environ.get("ROUTING_BIKE_URL", "http://routing-bike:5000"),
    "car": os.environ.get("ROUTING_CAR_URL", "http://routing-car:5000"),
}

# ------------------------------------------------------------
# apps and middleware
# ------------------------------------------------------------

INSTALLED_APPS = [
    # django's built-in apps
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # geodjango, for the spatial fields and queries
    'django.contrib.gis',
    # number formatting in templates, e.g. 1,234
    'django.contrib.humanize',
    # the rest api, geojson output, filtering and cors
    'rest_framework',
    'rest_framework_gis',
    'django_filters',
    'corsheaders',
    # our own apps
    'gyms',
    'transit',
    'districts',
    'api',
    'dashboard',
]

# every request passes through these in order, and the response comes back through them in reverse
MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    # serves collected static files under gunicorn
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    # our own: only allow geolocation (see european_mapping/middleware.py)
    'european_mapping.middleware.PermissionsPolicyMiddleware',
]

# the top-level url list
ROOT_URLCONF = 'european_mapping.urls'

# templates are found in each app's templates folder
TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

# the app object gunicorn runs
WSGI_APPLICATION = 'european_mapping.wsgi.application'

# ------------------------------------------------------------
# database
# ------------------------------------------------------------

# postgresql with postgis, details from .env
DATABASES = {
    'default': {
        'ENGINE': 'django.contrib.gis.db.backends.postgis',
        'NAME': os.environ['DATABASE_NAME'],
        'USER': os.environ['DATABASE_USER'],
        'PASSWORD': os.environ['DATABASE_PASSWORD'],
        'HOST': os.environ['DATABASE_HOST'],
        'PORT': os.environ['DATABASE_PORT'],
    }
}

# rules new passwords have to pass at sign-up
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# ------------------------------------------------------------
# language and time
# ------------------------------------------------------------

LANGUAGE_CODE = 'en-ie'
TIME_ZONE = 'Europe/Dublin'
USE_I18N = True
USE_TZ = True

# ------------------------------------------------------------
# static files
# ------------------------------------------------------------

STATIC_URL = 'static/'
# our css, js and icons, if the folder is there
STATICFILES_DIRS = [BASE_DIR / 'static'] if (BASE_DIR / 'static').is_dir() else []
# in docker this points outside the code folder (see dockerfile), so the dev bind mount can't hide it
STATIC_ROOT = Path(os.environ.get("STATIC_ROOT", BASE_DIR / "staticfiles"))
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    # compressed, cache-busting file names (e.g. base.8f3a1c.css) served by whitenoise
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# new tables get 64-bit auto-incrementing ids
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# shared cache in postgresql, so api rate limits count across all gunicorn workers
# (the table is created by `createcachetable` in entrypoint.sh)
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.db.DatabaseCache',
        'LOCATION': 'django_cache',
    }
}

# ------------------------------------------------------------
# login
# ------------------------------------------------------------

# where to send people to log in, and where they land after logging in or out
LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'dashboard_index'
LOGOUT_REDIRECT_URL = 'dashboard_index'

# ------------------------------------------------------------
# security headers and cookies
# ------------------------------------------------------------

# safe over plain http, so always on
SECURE_CONTENT_TYPE_NOSNIFF = True                   # x-content-type-options: nosniff
X_FRAME_OPTIONS = "DENY"                             # can't be embedded in other sites (clickjacking)
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
SESSION_COOKIE_HTTPONLY = True                       # javascript can't read the login cookie
SESSION_COOKIE_SAMESITE = "Lax"                      # not sent on cross-site requests
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 8                     # log out after 8 hours (django's default is 2 weeks)

# https-only settings: turned on with use_https=true when served over tls (e.g. behind caddy)
if USE_HTTPS:
    SESSION_COOKIE_SECURE = True                     # cookies only travel over https
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = True                       # http:// -> https://
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")   # trust the proxy's https flag
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30          # browsers remember "https only" for 30 days
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

# ------------------------------------------------------------
# rest api
# ------------------------------------------------------------

REST_FRAMEWORK = {
    # anyone can read; only logged-in users can create, update or delete (views can set stricter rules)
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticatedOrReadOnly',
    ],
    # json for the page, plus the clickable browsable api
    'DEFAULT_RENDERER_CLASSES': [
        'rest_framework.renderers.JSONRenderer',
        'rest_framework.renderers.BrowsableAPIRenderer',
    ],
    # ?field= filters, ?search= and ?ordering= on every list
    'DEFAULT_FILTER_BACKENDS': [
        'django_filters.rest_framework.DjangoFilterBackend',
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 100,
    # one json error shape for every api error (see api/exceptions.py)
    'EXCEPTION_HANDLER': 'api.exceptions.api_exception_handler',
    # rate limiting: too many requests get 429 too many requests
    'DEFAULT_THROTTLE_CLASSES': [
        'rest_framework.throttling.AnonRateThrottle',
        'rest_framework.throttling.UserRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon': os.environ.get('API_RATE_ANON', '100/minute'),
        'user': os.environ.get('API_RATE_USER', '300/minute'),
    },
}

# cors is only opened up in development
CORS_ALLOW_ALL_ORIGINS = DEBUG
