"""Open orders (pay later): create an order and its first token with no payment, add items as add-on
tokens, cancel a sent item or the whole order (with a reason, who and when), and settle the order into
an invoice through the same core as Create invoice. Every write is one transaction. Stock is used when
the invoice is made (create_invoice_from_lines), never when a token is sent."""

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

from .exceptions import OrderRuleError, TokensStillOpen
from .models import (
    DiningTable,
    KitchenNotice,
    Order,
    OrderItem,
    OrderItemStatus,
    OrderMode,
    OrderStatus,
    OrderType,
    Token,
    TokenStatus,
)
from .service import create_token_for_order

LABEL_MAX = 60
NOTE_MAX = 120
KEY_MAX = 64
ZERO = Decimal("0")

CANCEL_REASONS = {
    "wrong_order": "Wrong order",
    "changed_mind": "Customer changed mind",
    "out_of_stock": "Out of stock",
    "other": "Other",
}


def _key(data) -> str | None:
    key = str(data.get("idempotency_key") or "").strip() or None
    if key and len(key) > KEY_MAX:
        raise InvoiceValidationError({"idempotency_key": "The key is too long."})
    return key


def _qty_text(value: Decimal) -> str:
    text = format(value.normalize(), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _clean_items(business: Business, data) -> tuple[list[dict], list[str]]:
    """The cleaned lines (same rules as a bill) and their kitchen notes."""
    raw_items = data.get("items")
    if not isinstance(raw_items, list):
        raw_items = []
    lines, row_errors, line_errors = _clean_lines(business, raw_items)
    field_errors = {"items" if name == "lines" else name: m for name, m in line_errors.items()}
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
    return lines, notes


def _new_items(order: Order, lines: list[dict], notes: list[str]) -> list[OrderItem]:
    return OrderItem.objects.bulk_create(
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


def running_total(order: Order) -> Decimal:
    return sum(
        (i.rate * i.quantity for i in order.items.all() if i.status == OrderItemStatus.ACTIVE),
        start=ZERO,
    ).quantize(Decimal("0.01"))


def create_open_order(*, business: Business, user, data) -> dict:
    """Returns {"order", "token", "created"}. No payment, no invoice."""
    if not isinstance(data, dict):
        raise InvoiceValidationError({"items": "Add at least one item."})
    if not business.settings.open_orders_enabled:
        raise OrderRuleError("Open orders are off. Turn them on in Orders & Kitchen settings.")
    key = _key(data)
    if key:
        existing = Order.objects.filter(business=business, idempotency_key=key).first()
        if existing:
            return {
                "order": existing,
                "token": existing.tokens.order_by("id").first(),
                "created": False,
            }

    field_errors: dict = {}
    label = str(data.get("label") or "").strip()
    if len(label) > LABEL_MAX:
        field_errors["label"] = f"Keep the label under {LABEL_MAX} characters."
    order_type = data.get("order_type")
    if order_type not in OrderType.values:
        field_errors["order_type"] = "Choose dine-in, takeaway or delivery."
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
    try:
        lines, notes = _clean_items(business, data)
    except InvoiceValidationError as exc:
        raise InvoiceValidationError({**field_errors, **exc.field_errors}, exc.row_errors) from None
    if field_errors:
        raise InvoiceValidationError(field_errors)

    with transaction.atomic():
        order = Order.objects.create(
            business=business,
            label=label,
            table=table,
            order_type=order_type,
            mode=OrderMode.OPEN,
            status=OrderStatus.OPEN,
            opened_by=user,
            idempotency_key=key,
        )
        items = _new_items(order, lines, notes)
        token = create_token_for_order(order, items, user)
        log_action(
            user=user, action="order.open", business=business, order_id=order.id, token_id=token.id
        )
    return {"order": order, "token": token, "created": True}


def add_items(*, business: Business, user, order: Order, data) -> dict:
    """Items added to an open order go to the kitchen as an Add-on token."""
    if not isinstance(data, dict):
        raise InvoiceValidationError({"items": "Add at least one item."})
    key = _key(data)
    if key:
        existing = Token.objects.filter(business=business, idempotency_key=key).first()
        if existing:
            return {"order": order, "token": existing, "created": False}
    lines, notes = _clean_items(business, data)
    with transaction.atomic():
        locked = Order.objects.select_for_update().get(id=order.id)
        if locked.status != OrderStatus.OPEN:
            raise OrderRuleError("This order is already closed, so items can't be added.")
        items = _new_items(locked, lines, notes)
        token = create_token_for_order(locked, items, user, is_addon=True, idempotency_key=key)
        if locked.bill_printed_at is not None:
            locked.bill_printed_at = None  # more was ordered: the printed bill is out of date
            locked.save(update_fields=["bill_printed_at"])
        log_action(
            user=user,
            action="order.add_items",
            business=business,
            order_id=locked.id,
            token_id=token.id,
        )
    return {"order": locked, "token": token, "created": True}


def _reason(data) -> str:
    code = data.get("reason")
    if code not in CANCEL_REASONS:
        raise OrderRuleError("Choose a reason.")
    text = CANCEL_REASONS[code]
    note = str(data.get("note") or "").strip()
    if len(note) > NOTE_MAX:
        raise OrderRuleError(f"Keep the note under {NOTE_MAX} characters.")
    if code == "other" and not note:
        raise OrderRuleError("Say what the reason is.")
    return f"{text}: {note}" if note else text


def _notice(business: Business, token: Token, text: str, detail: str = "") -> None:
    """A dismissible line on the Kitchen board, only while the token is still being cooked."""
    if token.status == TokenStatus.OPEN:
        KitchenNotice.objects.create(
            business=business, token=token, text=text[:200], detail=detail[:300]
        )


def _drop_empty_token(token: Token) -> None:
    if not token.items.filter(status=OrderItemStatus.ACTIVE).exists():
        if token.status != TokenStatus.CANCELLED:
            token.status = TokenStatus.CANCELLED
            token.save(update_fields=["status"])


def locked_item_query(order: Order, item_id: int):
    """The row-locked lookup of one item. It must not select_related the (nullable) token: PostgreSQL
    refuses FOR UPDATE on the nullable side of an outer join, which made "Cancel or reduce" fail with
    a server error on a real database while SQLite let it through. The token is read afterwards."""
    return OrderItem.objects.select_for_update().filter(id=item_id, order=order)


def cancel_item(*, business: Business, user, order: Order, item_id: int, data) -> OrderItem:
    """Cancels a sent item, or reduces its quantity. The removed part is kept as a cancelled line with
    its reason, who and when."""
    reason = _reason(data)
    with transaction.atomic():
        locked = Order.objects.select_for_update().get(id=order.id)
        if locked.status != OrderStatus.OPEN:
            raise OrderRuleError("This order is already billed or cancelled.")
        item = locked_item_query(locked, item_id).first()
        if item is None:
            raise OrderRuleError("That item is not on this order.")
        if item.status != OrderItemStatus.ACTIVE:
            raise OrderRuleError("That item is already cancelled.")
        raw = data.get("quantity")
        if raw in (None, ""):
            quantity = item.quantity
        else:
            try:
                quantity = Decimal(str(raw))
            except InvalidOperation:
                raise OrderRuleError("Enter a valid quantity.") from None
        if quantity <= ZERO or quantity > item.quantity:
            raise OrderRuleError("Choose how many to cancel, up to what was ordered.")
        now = timezone.now()
        if quantity == item.quantity:
            item.status = OrderItemStatus.CANCELLED
            item.cancelled_at = now
            item.cancel_reason = reason
            item.cancelled_by = user
            item.save(update_fields=["status", "cancelled_at", "cancel_reason", "cancelled_by"])
            cancelled = item
        else:
            item.quantity = item.quantity - quantity
            item.save(update_fields=["quantity"])
            cancelled = OrderItem.objects.create(
                order=locked,
                sell_item=item.sell_item,
                name=item.name,
                rate=item.rate,
                quantity=quantity,
                note=item.note,
                status=OrderItemStatus.CANCELLED,
                token=item.token,
                cancelled_at=now,
                cancel_reason=reason,
                cancelled_by=user,
            )
        token = item.token
        if token is not None:
            _notice(
                business,
                token,
                f"Cancelled: {_qty_text(quantity)} × {item.name}",
                f"{token.display} · {locked.label} · {reason}",
            )
            _drop_empty_token(token)
        log_action(
            user=user,
            action="order.cancel_item",
            business=business,
            order_id=locked.id,
            item_id=item.id,
            quantity=str(quantity),
            reason=reason,
        )
    return cancelled


def cancel_order(*, business: Business, user, order: Order, data) -> Order:
    """Cancels a whole order that has not been billed: every line and every token."""
    reason = _reason(data)
    with transaction.atomic():
        locked = Order.objects.select_for_update().get(id=order.id)
        if locked.status != OrderStatus.OPEN or locked.invoice_id is not None:
            raise OrderRuleError("This order is already billed or cancelled.")
        now = timezone.now()
        OrderItem.objects.filter(order=locked, status=OrderItemStatus.ACTIVE).update(
            status=OrderItemStatus.CANCELLED,
            cancelled_at=now,
            cancel_reason=reason,
            cancelled_by=user,
        )
        for token in Token.objects.select_for_update().filter(order=locked):
            _notice(
                business,
                token,
                "Cancelled: whole order",
                f"{token.display} · {locked.label} · {reason}",
            )
            if token.status != TokenStatus.CANCELLED:
                token.status = TokenStatus.CANCELLED
                token.save(update_fields=["status"])
        locked.status = OrderStatus.CANCELLED
        locked.cancel_reason = reason
        locked.closed_at = now
        locked.closed_by = user
        locked.save(update_fields=["status", "cancel_reason", "closed_at", "closed_by"])
        log_action(
            user=user,
            action="order.cancel",
            business=business,
            order_id=locked.id,
            reason=reason,
        )
    return locked


def settle_lines(order: Order) -> tuple[list[dict], list[dict]]:
    """The invoice lines for an order: its active items, the same dish at the same rate merged."""
    merged: dict[tuple, dict] = {}
    for item in order.items.all():
        if item.status != OrderItemStatus.ACTIVE:
            continue
        if item.sell_item_id is None:
            raise OrderRuleError(f"{item.name} is no longer on the menu. Cancel that item first.")
        key = (item.sell_item_id, item.rate)
        row = merged.setdefault(
            key,
            {"sell_item": item.sell_item_id, "quantity": ZERO, "rate": str(item.rate)},
        )
        row["quantity"] += item.quantity
    raw = [{**row, "quantity": str(row["quantity"])} for row in merged.values()]
    return raw, []


def settle_order(*, business: Business, user, order: Order, data) -> dict:
    """Bill & pay: makes the invoice from the non-cancelled lines (GST, numbering and payment as in
    Create invoice), closes the order. Returns {"order", "invoice", "created"}."""
    if not isinstance(data, dict):
        data = {}
    key = _key(data)
    if key:
        existing = Invoice.objects.filter(business=business, idempotency_key=key).first()
        if existing:
            found = Order.objects.filter(invoice=existing).first()
            if found:
                return {"order": found, "invoice": existing, "created": False}

    field_errors: dict = {}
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
    client_totals = {}
    for name in ("subtotal", "tax_amount", "total"):
        raw = data.get(name)
        if raw in (None, ""):
            continue
        try:
            client_totals[name] = Decimal(str(raw))
        except InvalidOperation:
            field_errors[name] = "Enter a valid amount."
    payment, payment_errors = parse_payment(business, data.get("payment"))
    field_errors.update(payment_errors)
    try:
        tab = parse_tab(business, data.get("tab"), payment)
    except InvoiceValidationError as exc:
        field_errors.update(exc.field_errors)
        tab = None
    if field_errors:
        raise InvoiceValidationError(field_errors)

    with transaction.atomic():
        locked = Order.objects.select_for_update().get(id=order.id)
        if locked.status == OrderStatus.CLOSED and locked.invoice_id is not None:
            return {"order": locked, "invoice": locked.invoice, "created": False}
        if locked.status != OrderStatus.OPEN:
            raise OrderRuleError("This order was cancelled, so it can't be billed.")
        still_cooking = list(
            locked.tokens.filter(status=TokenStatus.OPEN).order_by("created_at", "id")
        )
        if still_cooking and data.get("confirm_open_tokens") is not True:
            names = ", ".join(t.display for t in still_cooking)
            noun = "Token" if len(still_cooking) == 1 else "Tokens"
            verb = "is" if len(still_cooking) == 1 else "are"
            raise TokensStillOpen(f"{noun} {names} {verb} still in the kitchen. Bill anyway?")
        raw_lines, _ = settle_lines(locked)
        lines, row_errors, line_errors = _clean_lines(business, raw_lines)
        if line_errors or row_errors:
            raise OrderRuleError(
                "This order has no items to bill."
                if not raw_lines
                else "An item on this order can't be billed. Check the menu and try again."
            )
        invoice, created = create_invoice_from_lines(
            business=business,
            user=user,
            lines=lines,
            sale_date=business_today(business),
            customer_name=customer_name,
            customer_phone=customer_phone,
            client_totals=client_totals,
            payment=payment,
            tab=tab,
            allow_balance=True,
            idempotency_key=key,
        )
        if not created:
            found = Order.objects.filter(invoice=invoice).first()
            if found:
                return {"order": found, "invoice": invoice, "created": False}
        locked.invoice = invoice
        locked.status = OrderStatus.CLOSED
        locked.closed_at = timezone.now()
        locked.closed_by = user
        locked.save(update_fields=["invoice", "status", "closed_at", "closed_by"])
        # The customer is paying, so any Done token has reached them: stop it showing as Ready.
        locked.tokens.filter(status=TokenStatus.CLOSED, delivered_at__isnull=True).update(
            delivered_at=timezone.now(), delivered_by=user
        )
        log_action(
            user=user,
            action="order.settle",
            business=business,
            order_id=locked.id,
            invoice_id=invoice.id,
        )
    return {"order": locked, "invoice": invoice, "created": True}
