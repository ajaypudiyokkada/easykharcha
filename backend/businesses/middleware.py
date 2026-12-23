"""A read-only business (businesses/billing.py) can read everything and write nothing: every
non-GET request under /api/v1/businesses/<id>/ is refused with a 402. Signing in, refreshing a session
and viewing or printing old bills are reads or live outside that path, so they keep working."""

import re

from django.http import JsonResponse

from .billing import is_read_only, read_only_message
from .models import Business

WRITE_PATH = re.compile(r"^/api/v1/businesses/(\d+)/")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class ReadOnlyBusinessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method not in SAFE_METHODS:
            match = WRITE_PATH.match(request.path)
            if match:
                business = Business.objects.filter(pk=int(match.group(1))).first()
                if business is not None and is_read_only(business):
                    return JsonResponse(
                        {"error": {"code": "read_only", "message": read_only_message()}},
                        status=402,
                    )
        return self.get_response(request)
