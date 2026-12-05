# ------------------------------------------------------------
# api error format
# ------------------------------------------------------------

# one consistent json error format for the whole api. every error response looks like
#   {"error": "short, human-readable message", "code": "machine_readable_code", "details": {...}}
# where details is only there when there's more to say, e.g. per-field validation errors.
# drf's own errors (validation, 404, permissions, throttling) are rewrapped into it, and errors drf
# doesn't handle (database, geometry, unexpected bugs) become json instead of django's html error page
import logging

from django.conf import settings
from django.contrib.gis.gdal import GDALException
from django.contrib.gis.geos import GEOSException
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import DataError, IntegrityError, InterfaceError, OperationalError
from rest_framework import exceptions
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler
from rest_framework.views import set_rollback

logger = logging.getLogger(__name__)

# machine-readable code for each http status drf can produce
STATUS_CODES = {
    400: "bad_request",
    401: "not_authenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    406: "not_acceptable",
    415: "unsupported_media_type",
    429: "throttled",
    503: "service_unavailable",
}
# how many field errors are named in the one-line summary
MAX_SUMMARY_FIELDS = 3


# ------------------------------------------------------------
# building the error body
# ------------------------------------------------------------

# the {"error", "code", "details"} dict
def error_body(message, code, details=None):
    body = {"error": message, "code": code}
    if details:
        body["details"] = details
    return body


# flattens drf error structures (dicts, lists, errordetail) into plain strings
def _messages(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _messages(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _messages(item)
    else:
        yield str(value)


# one readable sentence from validation details, e.g. "lat: this parameter is required."
def _summary(details):
    if not isinstance(details, dict):
        return " ".join(_messages(details))
    parts = []
    for field, value in details.items():
        text = " ".join(_messages(value))
        parts.append(text if field == "non_field_errors" else f"{field}: {text}")
    shown = "; ".join(parts[:MAX_SUMMARY_FIELDS])
    hidden = len(parts) - MAX_SUMMARY_FIELDS
    return f"{shown} (and {hidden} more)" if hidden > 0 else shown


# an error response with the status, after undoing any unfinished database changes
def _respond(status_code, code, message, details=None):
    # don't leave a half-finished database transaction behind
    set_rollback()
    return Response(error_body(message, code, details), status=status_code)


# ------------------------------------------------------------
# the exception handler
# ------------------------------------------------------------

# drf calls this for every exception raised in an api view (set in settings.rest_framework)
def api_exception_handler(exc, context):
    # 1. errors drf understands: keep its status code and headers (e.g. retry-after), change the body
    response = drf_exception_handler(exc, context)
    if response is not None:
        if isinstance(exc, exceptions.ValidationError):
            details = response.data
            response.data = error_body(_summary(details) or "Validation failed.", "validation_error", details)
        else:
            detail = response.data.get("detail") if isinstance(response.data, dict) else response.data
            response.data = error_body(str(detail), STATUS_CODES.get(response.status_code, "error"))
        return response

    # 2. errors drf doesn't handle: turn them into json instead of an html error page
    path = getattr(context.get("request"), "path", "?")

    # a model's own validation failed
    if isinstance(exc, DjangoValidationError):
        details = exc.message_dict if hasattr(exc, "error_dict") else {"non_field_errors": exc.messages}
        return _respond(400, "validation_error", _summary(details) or "Validation failed.", details)

    # a shape that couldn't be read
    if isinstance(exc, (GEOSException, GDALException)):
        logger.warning("Unreadable geometry on %s: %s", path, exc)
        return _respond(400, "invalid_geometry", "The geometry sent is not valid.")

    # the database refused a value (wrong type, too long, out of range)
    if isinstance(exc, DataError):
        logger.warning("Database rejected data on %s: %s", path, exc)
        return _respond(400, "invalid_data", "Some of the values sent were rejected. Check them and try again.")

    # e.g. a uniqueness rule
    if isinstance(exc, IntegrityError):
        logger.warning("Integrity error on %s: %s", path, exc)
        return _respond(409, "conflict", "This conflicts with data that already exists.")

    # database down or connection lost
    if isinstance(exc, (OperationalError, InterfaceError)):
        logger.error("Database unavailable on %s", path, exc_info=exc)
        return _respond(503, "service_unavailable", "The database is temporarily unavailable. Please try again shortly.")

    # while developing, let django show its full traceback page
    if settings.DEBUG:
        return None

    # anything else is a bug: log it and give a general message
    logger.error("Unhandled error on %s", path, exc_info=exc)
    return _respond(500, "server_error", "Something went wrong on our side. The error has been logged.")
