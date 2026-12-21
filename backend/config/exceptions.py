"""One error shape for every endpoint: {"error": {"code": "...", "message": "..."}}."""

import logging

from django.http import Http404
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler
from rest_framework.views import set_rollback

logger = logging.getLogger("django.request")


def exception_handler(exc, context):
    response = drf_exception_handler(exc, context)
    if response is None:
        return _server_error(exc, context)

    if isinstance(exc, Http404):
        code, message = "not_found", "Not found."
    elif isinstance(exc, PermissionDenied):
        code, message = "forbidden", "Forbidden."
    else:
        code = getattr(exc, "default_code", "error")
        message = _first_message(response.data)

    body = {"error": {"code": code, "message": message}}
    row_errors = getattr(exc, "row_errors", None)
    if row_errors is not None:
        body["row_errors"] = row_errors
    field_errors = getattr(exc, "field_errors", None)
    if field_errors is not None:
        body["field_errors"] = field_errors
    item_ids = getattr(exc, "item_ids", None)
    if item_ids is not None:
        body["item_ids"] = item_ids
    extra = getattr(exc, "extra", None)
    if extra:
        body.update(extra)
    existing_count = getattr(exc, "existing_count", None)
    if existing_count is not None:
        body["existing_count"] = existing_count
    items_summary = getattr(exc, "items_summary", None)
    if items_summary is not None:
        body["items_summary"] = items_summary
    used_in_names = getattr(exc, "used_in_names", None)
    if used_in_names is not None:
        body["used_in_names"] = used_in_names

    return Response(body, status=response.status_code)


def _first_message(detail) -> str:
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list) and detail:
        return _first_message(detail[0])
    if isinstance(detail, dict):
        for key, value in detail.items():
            message = _first_message(value)
            return message if key in ("detail", "non_field_errors") else f"{key}: {message}"
    return "Request failed."


def _server_error(exc, context) -> Response:
    """An exception nothing handled. Without this Django answers with an HTML 500 page and, because
    DRF re-raises, the traceback only reaches the log if LOGGING asks for it — log it here with the
    request, and answer in the one error shape."""
    request = context.get("request") if context else None
    logger.error(
        "Unhandled %s on %s %s",
        type(exc).__name__,
        getattr(request, "method", "?"),
        getattr(request, "path", "?"),
        exc_info=exc,
    )
    set_rollback()
    return Response(
        {"error": {"code": "server_error", "message": "Something went wrong on our side."}},
        status=500,
    )
