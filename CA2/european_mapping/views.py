# ------------------------------------------------------------
# error pages
# ------------------------------------------------------------

# /api/ paths get json in the same shape as the api, everything else gets a friendly html page
from django.http import JsonResponse
from django.template.loader import render_to_string
from django.http import HttpResponse

from api.exceptions import error_body

# for each status: the error code, the page title and the message shown
PAGES = {
    400: ("bad_request", "Bad request", "That request could not be understood."),
    403: ("forbidden", "Access denied", "You don't have permission to view this page."),
    404: ("not_found", "Page not found", "We couldn't find the page you were looking for."),
    500: ("server_error", "Something went wrong", "An unexpected error occurred on our side. Please try again shortly."),
}


# builds the json or html error response for a status
def _respond(request, status):
    code, title, message = PAGES[status]
    if request.path.startswith("/api/"):
        return JsonResponse(error_body(message, code), status=status)
    # rendered without request/context processors so it still works if the database is down
    html = render_to_string("dashboard/error.html", {"status": status, "title": title, "message": message})
    return HttpResponse(html, status=status)


# django calls these four when a request goes wrong (see handler400 to handler500 in urls.py)
def bad_request(request, exception=None):
    return _respond(request, 400)


def permission_denied(request, exception=None):
    return _respond(request, 403)


def not_found(request, exception=None):
    return _respond(request, 404)


def server_error(request):
    return _respond(request, 500)
