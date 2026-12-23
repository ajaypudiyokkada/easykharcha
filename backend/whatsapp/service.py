"""When an automatic WhatsApp bill is queued, sent, and how Meta's status callbacks update it."""

import logging
from decimal import Decimal

from businesses.models import BusinessSettings
from businesses.plans import (
    consume_whatsapp_bill,
    refund_whatsapp_bill,
    whatsapp_bill_limit,
)
from invoices.models import Invoice, InvoiceSource, InvoiceStatus, WaStatus

from . import client

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
# A status only moves forward; a failure after "delivered" or "read" is ignored.
RANK = {
    "": 0,
    WaStatus.QUEUED: 1,
    WaStatus.SENT: 2,
    WaStatus.DELIVERED: 3,
    WaStatus.READ: 4,
}


def to_wa_number(phone: str) -> str | None:
    """'+919876543210', '9876543210', '09876543210' -> '919876543210'; anything else None."""
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        return "91" + digits
    return None


def wanted(invoice: Invoice) -> bool:
    """True when this bill should go out automatically: the switch is on, the plan (or the admin
    override) allows it, the invoice is a live customer bill and it has a usable phone."""
    if invoice.wa_status or invoice.status != InvoiceStatus.POSTED:
        return False
    if invoice.source != InvoiceSource.CREATED or to_wa_number(invoice.customer_phone) is None:
        return False
    if not BusinessSettings.objects.filter(
        business_id=invoice.business_id, whatsapp_auto_bills=True
    ).exists():
        return False
    return whatsapp_bill_limit(invoice.business) > 0


def queue_bill(invoice: Invoice) -> bool:
    """Marks the bill queued; the worker sends it, never the request. Once per invoice."""
    if not wanted(invoice):
        return False
    Invoice.objects.filter(pk=invoice.pk, wa_status="").update(wa_status=WaStatus.QUEUED)
    invoice.wa_status = WaStatus.QUEUED
    return True


def on_invoice_saved(sender, instance, created, **kwargs):
    if created and instance.customer_phone:
        try:
            queue_bill(instance)
        except Exception:  # noqa: BLE001 - never let this stop a bill being saved
            logger.exception("Could not queue the WhatsApp bill for invoice %s", instance.pk)


def _amount(total: Decimal) -> str:
    text = f"{total:.2f}"
    return text[:-3] if text.endswith(".00") else text


def _fail(invoice: Invoice, message: str) -> None:
    Invoice.objects.filter(pk=invoice.pk).update(wa_status=WaStatus.FAILED, wa_error=message[:300])


def send_one(invoice: Invoice) -> str:
    """Sends one queued bill. Returns the new wa_status (queued again when worth a retry)."""
    business = invoice.business
    number = to_wa_number(invoice.customer_phone)
    switched_on = BusinessSettings.objects.filter(
        business=business, whatsapp_auto_bills=True
    ).exists()
    if number is None or invoice.status != InvoiceStatus.POSTED or not switched_on:
        _fail(invoice, "Not sent: the bill can't go out automatically.")
        return WaStatus.FAILED
    if not consume_whatsapp_bill(business):
        _fail(invoice, "This month's WhatsApp bill limit is used up.")
        return WaStatus.FAILED
    try:
        message_id = client.send_bill_message(
            to=number,
            business_name=business.name,
            number=invoice.number,
            amount=_amount(invoice.total),
            token=invoice.public_token,
        )
    except client.WhatsAppError as error:
        refund_whatsapp_bill(business)
        attempts = invoice.wa_attempts + 1
        if error.retry and attempts < MAX_ATTEMPTS:
            Invoice.objects.filter(pk=invoice.pk).update(
                wa_attempts=attempts, wa_error=error.message[:300]
            )
            return WaStatus.QUEUED
        Invoice.objects.filter(pk=invoice.pk).update(
            wa_status=WaStatus.FAILED, wa_attempts=attempts, wa_error=error.message[:300]
        )
        return WaStatus.FAILED
    Invoice.objects.filter(pk=invoice.pk).update(
        wa_status=WaStatus.SENT,
        wa_message_id=message_id,
        wa_error="",
        wa_attempts=invoice.wa_attempts + 1,
    )
    return WaStatus.SENT


def send_queued(batch: int = 5) -> int:
    """The worker's job: sends up to `batch` queued bills, oldest first. Returns how many it tried."""
    rows = list(
        Invoice.objects.filter(wa_status=WaStatus.QUEUED)
        .select_related("business")
        .order_by("id")[:batch]
    )
    for invoice in rows:
        try:
            send_one(invoice)
        except Exception:  # noqa: BLE001 - one bad bill must not stop the others or the worker
            logger.exception("WhatsApp bill for invoice %s failed unexpectedly", invoice.pk)
            _fail(invoice, "Could not send this bill. Send it manually.")
    return len(rows)


def apply_status(message_id: str, status: str, error: str = "") -> bool:
    """Meta's status callback. Moves the status forward only; a failure counts only while the
    message has not been delivered. Returns True when a bill changed."""
    if not message_id:
        return False
    invoice = Invoice.objects.filter(wa_message_id=message_id).first()
    if invoice is None:
        return False
    if status == "failed":
        if RANK.get(invoice.wa_status, 0) >= RANK[WaStatus.DELIVERED]:
            return False
        Invoice.objects.filter(pk=invoice.pk).update(
            wa_status=WaStatus.FAILED, wa_error=(error or "WhatsApp could not deliver it.")[:300]
        )
        return True
    if status not in (WaStatus.SENT, WaStatus.DELIVERED, WaStatus.READ):
        return False
    if RANK.get(invoice.wa_status, 0) >= RANK[status] and invoice.wa_status != WaStatus.FAILED:
        return False
    Invoice.objects.filter(pk=invoice.pk).update(wa_status=status, wa_error="")
    return True
