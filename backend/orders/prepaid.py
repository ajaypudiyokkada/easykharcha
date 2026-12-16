"""POST orders/prepaid/: a paid-at-once counter order. ONE transaction creates the Order, its items,
the first Token and the invoice (through the same core as Create invoice), then closes the order.
Anything that fails leaves nothing behind, not even a token or invoice number."""

from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from accounts.contact import MOBILE_MESSAGE, clean_mobile
from audit.log import log_action
from businesses.models import Business
from invoices.exceptions import InvoiceValidationError
from invoices.models import Invoice
from invoices.payment import parse_payment
from invoices.service import _clean_lines, create_invoice_from_lines
from sales.service import business_today
from tabs.service import parse_tab

from .exceptions import OrderRuleError
from .models import DiningTable, Order, OrderItem, OrderMode, OrderStatus, OrderType
from .service import create_token_for_order

LABEL_MAX = 60
NOTE_MAX = 120
KEY_MAX = 64
_UNPAID = "A prepaid order must be paid. Choose how the customer paid."


class _Replay(Exception):
    """The idempotency key was already used: roll this attempt back and hand back the first result."""

    def __init__(self, invoice: Invoice):
        self.invoice = invoice


def _result(order: Order, created: bool) -> dict:
    token = order.tokens.order_by("id").first()
    return {"order": order, "invoice": order.invoice, "token": token, "created": created}


def _replayed(invoice: Invoice) -> dict | None:
    order = Order.objects.filter(invoice=invoice).select_related("invoice").first()
    return _result(order, False) if order else None


def create_prepaid_order(*, business: Business, user, data) -> dict:
    """Returns {"order", "invoice", "token", "created"}; `created` is False for a replayed key."""
    if not isinstance(data, dict):
        raise InvoiceValidationError({"items": "Add at least one item."})
    if data.get("mode") not in (None, "", OrderMode.PREPAID):
        if data.get("mode") == OrderMode.OPEN:
            raise OrderRuleError("Open orders are not available yet.")
        raise OrderRuleError("Use mode prepaid.")

    key = str(data.get("idempotency_key") or "").strip() or None
    if key and len(key) > KEY_MAX:
        raise InvoiceValidationError({"idempotency_key": "The key is too long."})
    if key:
        existing = Invoice.objects.filter(business=business, idempotency_key=key).first()
        if existing:
            replay = _replayed(existing)
            if replay:
                return replay

    field_errors: dict = {}
    label = str(data.get("label") or "").strip()
    if len(label) > LABEL_MAX:
        field_errors["label"] = f"Keep the label under {LABEL_MAX} characters."
    order_type = data.get("order_type")
    if order_type not in OrderType.values:
        field_errors["order_type"] = "Choose dine-in, takeaway or delivery."

    # An optional table: it must be this business's, active, and only for a dine-in order. Its name
    # becomes the label.
    table = None
    raw_table = data.get("table")
    if raw_table not in (None, ""):
        if order_type != OrderType.DINE_IN:
            field_errors["table"] = "A table can only be chosen for a dine-in order."
        else:
            try:
                table = DiningTable.objects.filter(
                    business=business, is_active=True, id=int(raw_table)
                ).first()
            except (TypeError, ValueError):
                table = None
            if table is None:
                field_errors["table"] = "Choose a table from the list."
            else:
                label = table.name

    customer_name = str(data.get("customer_name") or "").strip()
    if len(customer_name) > 80:
        field_errors["customer_name"] = "Keep the name under 80 characters."
    customer_phone = ""
    raw_phone = str(data.get("customer_phone") or "").strip()
    if raw_phone:
        digits = clean_mobile(raw_phone)
        if digits is None:
            field_errors["customer_phone"] = MOBILE_MESSAGE
        else:
            customer_phone = f"+91{digits}"

    # Optional client totals, only ever checked against the server's own (like Create invoice).
    client_totals = {}
    for name in ("subtotal", "tax_amount", "total"):
        raw = data.get(name)
        if raw in (None, ""):
            continue
        try:
            client_totals[name] = Decimal(str(raw))
        except InvalidOperation:
            field_errors[name] = "Enter a valid amount."

    # Unpaid is refused outright: no payment object means the customer has not paid.
    payment, payment_errors = parse_payment(business, data.get("payment"))
    field_errors.update(payment_errors)
    try:
        tab = parse_tab(business, data.get("tab"), payment)
    except InvoiceValidationError as exc:
        field_errors.update(exc.field_errors)
        tab = None
    if payment is None and tab is None and not payment_errors:
        field_errors["payment_mode"] = _UNPAID

    raw_items = data.get("items")
    if not isinstance(raw_items, list):
        raw_items = []
    lines, row_errors, line_errors = _clean_lines(business, raw_items)
    field_errors.update(
        {"items" if name == "lines" else name: m for name, m in line_errors.items()}
    )
    notes: list[str] = []
    if not row_errors and not line_errors:
        for index, row in enumerate(raw_items, start=1):
            note = str(row.get("note") or "").strip()
            if len(note) > NOTE_MAX:
                row_errors.append(
                    {
                        "row": index,
                        "field": "note",
                        "message": f"Keep the note under {NOTE_MAX} characters.",
                    }
                )
            notes.append(note)

    if field_errors or row_errors:
        raise InvoiceValidationError(field_errors, row_errors)

    now_day = business_today(business)
    try:
        with transaction.atomic():
            order = Order.objects.create(
                business=business,
                label=label,
                table=table,
                order_type=order_type if order_type in OrderType.values else OrderType.TAKEAWAY,
                mode=OrderMode.PREPAID,
                status=OrderStatus.OPEN,
                opened_by=user,
            )
            items = OrderItem.objects.bulk_create(
                [
                    OrderItem(
                        order=order,
                        sell_item=line["sell_item"],
                        name=line["sell_item"].name,
                        rate=line["rate"],
                        quantity=line["quantity"],
                        note=notes[i],
                    )
                    for i, line in enumerate(lines)
                ]
            )
            # The invoice core can still refuse (GST setup, totals); that rolls the order back too.
            token = create_token_for_order(order, items, user)
            invoice, created = create_invoice_from_lines(
                business=business,
                user=user,
                lines=lines,
                sale_date=now_day,
                customer_name=customer_name,
                customer_phone=customer_phone,
                client_totals=client_totals,
                payment=payment,
                tab=tab,
                allow_balance=False,  # a prepaid order is paid in full before the token goes out
                idempotency_key=key,
            )
            if not created:
                raise _Replay(invoice)
            order.invoice = invoice
            order.status = OrderStatus.CLOSED
            order.closed_at = timezone.now()
            order.closed_by = user
            order.save(update_fields=["invoice", "status", "closed_at", "closed_by"])
            log_action(
                user=user,
                action="order.prepaid",
                business=business,
                order_id=order.id,
                invoice_id=invoice.id,
                token_id=token.id,
            )
    except _Replay as replay:
        found = _replayed(replay.invoice)
        if found:
            return found
        raise
    return _result(order, True)
