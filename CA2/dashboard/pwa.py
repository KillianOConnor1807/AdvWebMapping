# ------------------------------------------------------------
# progressive web app
# ------------------------------------------------------------

# the web manifest, service worker and offline page.
# the service worker is served by django at /sw.js (not from /static/) because a worker can only
# control pages at or below its own url. served from the site root it covers the whole app
from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.views.decorators.http import require_safe

# bump this to make every installed copy discard and re-download its cached app shell
PWA_VERSION = "1"

THEME = "#0A0A0C"       # matches the navbar colour in static/css/theme.css
BACKGROUND = "#111114"  # matches the page background


# ------------------------------------------------------------
# manifest
# ------------------------------------------------------------

# the "install me" description: name, icons, colours and how the app should open
@require_safe
def manifest(request):
    data = {
        "name": "Dublin Muay Thai Gym Finder",
        "short_name": "Gym Finder",
        "description": "Find Muay Thai gyms in Dublin and the Luas, DART and bus stops nearest to them.",
        "lang": "en-IE",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "any",
        "background_color": BACKGROUND,
        "theme_color": THEME,
        # normal icons, plus one with extra padding that phones can crop into a circle or square
        "icons": [
            {"src": static("icons/icon-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": static("icons/icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": static("icons/icon-maskable-512.png"), "sizes": "512x512", "type": "image/png",
             "purpose": "maskable"},
        ],
    }
    return JsonResponse(data, content_type="application/manifest+json")


# ------------------------------------------------------------
# service worker
# ------------------------------------------------------------

# the service worker script, rendered from a template so it can list the hashed static urls
@require_safe
def service_worker(request):
    # no request: nothing user-specific
    body = render_to_string("dashboard/sw.js", {"version": PWA_VERSION})
    response = HttpResponse(body, content_type="application/javascript")
    # browsers must re-check the worker so updates arrive
    response["Cache-Control"] = "no-cache"
    # lets the worker control the whole site
    response["Service-Worker-Allowed"] = "/"
    return response


# ------------------------------------------------------------
# offline page
# ------------------------------------------------------------

# shown when a page is requested without a network connection and has not been saved
@require_safe
def offline(request):
    return HttpResponse(render_to_string("dashboard/offline.html"))
