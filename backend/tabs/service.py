"""Guest tabs: opening a tab for a bill, balances, and settling payments (oldest bill first)."""

from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from audit.log import log_action
from businesses.models import Business
from invoices.exceptions import InvoiceValidationError
from invoices.models import (
    Invoice,
    InvoicePayment,
    InvoiceStatus,
    PaymentMode,
    PaymentStatus,
)
from invoices.payment import _set_status_from_lines, balance_due, claim_proof

from .models import Guest, Tab, TabPayment, TabPaymentAllocation, TabStatus

ZERO = Decimal("0")


def tabs_enabled(business: Business) -> bool:
    return bool(business.settings.guest_tabs_enabled)


def parse_tab(business: Business, raw, payment) -> dict | None:
    """Validates the optional `tab` of a bill: {"guest_id": n} or {"guest": {name, mobile,
    room_ref}}. Returns None when there is no tab. Raises InvoiceValidationError for a bad one;
    nothing is written here."""
    if raw in (None, "", {}):
        return None
    if not isinstance(raw, dict):
        raise InvoiceValidationError({"tab": "Choose whose tab this goes on."})
    if not tabs_enabled(business):
        raise InvoiceValidationError({"tab": "Guest tabs are not turned on."})
    if payment:
        raise InvoiceValidationError({"tab": "A bill on a tab can't also be paid now."})
    if raw.get("guest_id") not in (None, ""):
        try:
            guest_id = int(raw["guest_id"])
        except (TypeError, ValueError):
            raise InvoiceValidationError({"tab": "Choose whose tab this goes on."}) from None
        if not Guest.objects.filter(business=business, id=guest_id).exists():
            raise InvoiceValidationError({"tab": "That guest was not found."})
        return {"guest_id": guest_id}
    guest = raw.get("guest")
    if not isinstance(guest, dict):
        raise InvoiceValidationError({"tab": "Choose whose tab this goes on."})
    name = str(guest.get("name") or "").strip()
    mobile = str(guest.get("mobile") or "").strip()
    room = str(guest.get("room_ref") or "").strip()
    errors = {}
    if not name:
        errors["guest_name"] = "Enter the guest's name."
    elif len(name) > 120:
        errors["guest_name"] = "Keep the name under 120 characters."
    if len(mobile) > 15:
        errors["guest_mobile"] = "Keep the mobile number under 15 characters."
    if len(room) > 40:
        errors["guest_room"] = "Keep the room under 40 characters."
    if errors:
        raise InvoiceValidationError(errors)
    return {"guest": {"name": name, "mobile": mobile, "room_ref": room}}


def _next_number(business: Business) -> tuple[int, str]:
    # The business row is the lock: two bills opening tabs at once must not share a number.
    Business.objects.select_for_update().get(id=business.id)
    last = Tab.objects.filter(business=business).aggregate(m=Max("sequence_no"))["m"] or 0
    return last + 1, f"TAB-{last + 1:04d}"


def open_tab_for(business: Business, spec: dict) -> Tab:
    """The guest's open tab, created (with the guest, if new) when there is none. Call inside the
    transaction that saves the bill."""
    if "guest_id" in spec:
        guest = Guest.objects.get(business=business, id=spec["guest_id"])
    else:
        guest = Guest.objects.create(business=business, **spec["guest"])
    tab = Tab.objects.filter(guest=guest, status=TabStatus.OPEN).first()
    if tab is None:
        sequence_no, number = _next_number(business)
        tab = Tab.objects.create(
            business=business, guest=guest, sequence_no=sequence_no, number=number
        )
    return tab


def attach_invoice(invoice: Invoice, spec: dict) -> Tab:
    """Puts a freshly saved, unpaid bill on the guest's tab."""
    tab = open_tab_for(invoice.business, spec)
    invoice.tab = tab
    invoice.payment_status = PaymentStatus.ON_TAB
    fields = ["tab", "payment_status"]
    if not invoice.customer_name:
        invoice.customer_name = tab.guest.name[:120]
        fields.append("customer_name")
    if not invoice.customer_phone and tab.guest.mobile:
        digits = "".join(c for c in tab.guest.mobile if c.isdigit())[-10:]
        if len(digits) == 10:
            invoice.customer_phone = f"+91{digits}"
            fields.append("customer_phone")
    invoice.save(update_fields=fields)
    return tab


def live_invoices(tab: Tab):
    return tab.invoices.filter(status=InvoiceStatus.POSTED).order_by("sale_date", "id")


def totals(tab: Tab) -> dict:
    """Billed / paid / balance over the tab's bills that are not void."""
    billed = paid = ZERO
    for invoice in live_invoices(tab).prefetch_related("payments"):
        billed += invoice.total
        paid += invoice.total - balance_due(invoice)
    return {"billed": billed, "paid": paid, "balance": billed - paid}


def refresh_tab(tab: Tab) -> None:
    """Closes the tab once nothing is owed on it (also after a bill on it is voided)."""
    if tab.status == TabStatus.OPEN and totals(tab)["balance"] <= ZERO:
        tab.status = TabStatus.CLOSED
        tab.closed_at = timezone.now()
        tab.save(update_fields=["status", "closed_at"])


def _money(raw) -> Decimal | None:
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, ValueError):
        return None
    if not value.is_finite() or value != value.quantize(Decimal("0.01")):
        return None
    return value


def record_tab_payment(*, tab: Tab, user, raw) -> TabPayment:
    """One payment on a tab, applied to its bills oldest first, in one transaction. Refuses more than
    the balance; a non-cash payment needs a reference and a proof photo."""
    if not isinstance(raw, dict):
        raise InvoiceValidationError({"amount": "Enter the amount."})
    business = tab.business
    mode = raw.get("mode")
    errors = {}
    if mode not in PaymentMode.values:
        errors["mode"] = "Choose how the guest paid."
    amount = _money(raw.get("amount"))
    if amount is None or amount <= ZERO:
        errors["amount"] = "Enter an amount more than 0 (rupees and paise)."
    reference = str(raw.get("reference") or "").strip()
    proof_id = raw.get("proof_id")
    if mode in PaymentMode.values and mode != PaymentMode.CASH:
        if not reference:
            errors["reference"] = "Enter the reference number."
        if not proof_id:
            errors["proof_id"] = "Add a photo of the payment proof."
    if len(reference) > 60:
        errors["reference"] = "Keep the reference under 60 characters."
    if errors:
        raise InvoiceValidationError(errors)

    with transaction.atomic():
        locked = Tab.objects.select_for_update().get(id=tab.id)
        if locked.status != TabStatus.OPEN:
            raise InvoiceValidationError({"tab": "This tab is already closed."})
        balance = totals(locked)["balance"]
        if amount > balance:
            raise InvoiceValidationError(
                {"amount": f"That is more than the balance of ₹{balance}."}
            )
        proof = claim_proof(business, int(proof_id)) if proof_id and mode != "cash" else None
        payment = TabPayment.objects.create(
            tab=locked,
            amount=amount,
            mode=mode,
            reference=reference if mode != PaymentMode.CASH else "",
            proof=proof,
            received_by=user,
        )
        remaining = amount
        for invoice in live_invoices(locked).select_for_update().prefetch_related("payments"):
            if remaining <= ZERO:
                break
            due = balance_due(invoice)
            if due <= ZERO:
                continue
            part = min(due, remaining)
            InvoicePayment.objects.create(invoice=invoice, mode=mode, amount=part, created_by=user)
            TabPaymentAllocation.objects.create(tab_payment=payment, invoice=invoice, amount=part)
            invoice = Invoice.objects.get(id=invoice.id)
            _set_status_from_lines(invoice, user)
            remaining -= part
        refresh_tab(locked)
        log_action(
            user=user,
            action="tab.payment",
            business=business,
            tab_id=locked.id,
            number=locked.number,
            amount=str(amount),
            mode=mode,
        )
    return payment


def search_open_guests(business: Business, query: str):
    """Guests with an open tab, by name, mobile or room."""
    qs = Guest.objects.filter(business=business, tabs__status=TabStatus.OPEN).distinct()
    query = (query or "").strip()
    if query:
        qs = qs.filter(
            Q(name__icontains=query) | Q(mobile__icontains=query) | Q(room_ref__icontains=query)
        )
    return qs.order_by("name")[:30]
