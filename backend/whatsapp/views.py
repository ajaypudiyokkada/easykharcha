"""The public bill page's API and Meta's webhook."""

import hashlib
import hmac
import json
import logging

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from rest_framework.exceptions import NotFound
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from invoices.models import Invoice, InvoiceStatus
from invoices.payment import balance_due, derived_mode, paid_total
from orders.info import order_info

from .service import apply_status

logger = logging.getLogger(__name__)


class PublicBillThrottle(AnonRateThrottle):
    scope = "public_bill"

    def get_rate(self):
        return "60/min"


def _s(value):
    """Money and quantities go out as exact strings, as the rest of the API sends them."""
    return None if value is None else str(value)


def _line(line) -> dict:
    return {
        "name": line.name,
        "quantity": _s(line.quantity),
        "rate": _s(line.rate),
        "amount": _s(line.amount),
        "sac_code": line.sac_code,
    }


def bill_payload(invoice: Invoice) -> dict:
    """What the public page shows: the same facts as the WhatsApp text and the printed bill. Never
    the customer's name or phone, who made it, tips, cash received or change."""
    row = invoice.business.settings
    voided = invoice.status == InvoiceStatus.VOID
    order = order_info(invoice)
    tokens = [t["display"] for t in order["tokens"]] if order["tokens"] else []
    order_line = None
    if row.show_token_on_bill and order["order_id"] and tokens:
        label = order["order_label"]
        token = f"Token {', '.join(tokens)}"
        order_line = f"Order: {label} · {token}" if label else token
    return {
        "business": {
            "name": invoice.business.name,
            "address": row.bill_address,
            "phone": row.bill_phone,
            "gstin": row.bill_gstin,
        },
        "invoice": {
            "number": invoice.number,
            "sale_date": invoice.sale_date,
            "subtotal": _s(invoice.subtotal),
            "tax_rate": _s(invoice.tax_rate),
            "tax_amount": _s(invoice.tax_amount),
            "total": _s(invoice.total),
            "payment_status": invoice.payment_status,
            "payment_mode": derived_mode(invoice),
            "paid_total": _s(paid_total(invoice)),
            "balance_due": _s(balance_due(invoice)),
            "payments": [{"mode": p.mode, "amount": _s(p.amount)} for p in invoice.payments.all()],
            "lines": [_line(line) for line in invoice.lines.all()],
            "document_type": invoice.document_type,
            "gst_number": invoice.gst_number,
            "seller_name": invoice.seller_name,
            "seller_gstin": invoice.seller_gstin,
            "seller_address": invoice.seller_address,
            "tax_summary": invoice.tax_summary,
            "legal_note": invoice.legal_note,
            "order_line": order_line,
        },
        "voided": voided,
    }


class PublicBillView(APIView):
    """GET /public/bills/<token>/ — no sign-in. The token is the only key; an unknown one is a 404."""

    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [PublicBillThrottle]

    def get(self, request, token):
        invoice = (
            Invoice.objects.filter(public_token=token)
            .select_related("business", "business__settings")
            .prefetch_related("lines", "payments")
            .first()
        )
        if invoice is None:
            raise NotFound("This bill link isn't valid.")
        response = Response(bill_payload(invoice))
        response["X-Robots-Tag"] = "noindex, nofollow"
        response["Cache-Control"] = "no-store"
        return response


def _signature_ok(body: bytes, header: str) -> bool:
    secret = settings.WA_APP_SECRET
    if not secret or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[len("sha256=") :])


@csrf_exempt
def webhook(request):
    """Meta's callback. GET answers the one-time verification; POST carries message status updates
    and is accepted only with a valid X-Hub-Signature-256."""
    if request.method == "GET":
        token = settings.WA_VERIFY_TOKEN
        if (
            token
            and request.GET.get("hub.mode") == "subscribe"
            and hmac.compare_digest(request.GET.get("hub.verify_token", ""), token)
        ):
            return HttpResponse(request.GET.get("hub.challenge", ""), content_type="text/plain")
        return HttpResponse(status=403)
    if request.method != "POST":
        return HttpResponse(status=405)
    body = request.body
    if not _signature_ok(body, request.headers.get("X-Hub-Signature-256", "")):
        return HttpResponse(status=403)
    try:
        data = json.loads(body.decode("utf-8"))
    except ValueError:
        return HttpResponse(status=400)
    for entry in data.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            for status in (change.get("value") or {}).get("statuses", []) or []:
                errors = status.get("errors") or [{}]
                text = errors[0].get("title") or errors[0].get("message") or ""
                try:
                    apply_status(str(status.get("id", "")), str(status.get("status", "")), text)
                except Exception:  # noqa: BLE001 - always answer 200 so Meta doesn't keep retrying
                    logger.exception("Could not apply a WhatsApp status update")
    return HttpResponse(status=200)
