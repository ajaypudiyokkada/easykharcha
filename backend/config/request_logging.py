"""Two small API middlewares.

StockVersionMiddleware: a successful write under /api/v1/businesses/<id>/ bumps that business's stock
version (stock/on_hand_batch.py), so the cached stock figures are recomputed on the next read. It runs
after the view has returned, i.e. once the write is committed, and catches the writes a model signal
cannot see (bulk_create, queryset.update).

SlowRequestMiddleware: any API request slower than SLOW_REQUEST_MS (800 ms) is logged as one JSON line
with its path, status, time and number of database queries, to stdout like the error logging (config/exceptions.py), so a slow screen is easy to find in the
container log."""

import json
import logging
import re
import time

from django.conf import settings
from django.db import connection

logger = logging.getLogger("easykharcha.slow")

_BUSINESS_PATH = re.compile(r"^/api/v1/businesses/(\d+)/")
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class StockVersionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.method not in _SAFE_METHODS and response.status_code < 400:
            match = _BUSINESS_PATH.match(request.path)
            if match:
                from stock.on_hand_batch import bump_stock_version

                bump_stock_version(int(match.group(1)))
        return response


class SlowRequestMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith("/api/"):
            return self.get_response(request)
        queries = 0

        def count(execute, sql, params, many, context):
            nonlocal queries
            queries += 1
            return execute(sql, params, many, context)

        started = time.monotonic()
        with connection.execute_wrapper(count):
            response = self.get_response(request)
        elapsed_ms = round((time.monotonic() - started) * 1000)
        if elapsed_ms >= getattr(settings, "SLOW_REQUEST_MS", 800):
            logger.warning(
                json.dumps(
                    {
                        "event": "slow_request",
                        "method": request.method,
                        "path": request.path,
                        "status": response.status_code,
                        "ms": elapsed_ms,
                        "queries": queries,
                    }
                )
            )
        return response
