"""Saving and voiding a customer bill. One transaction does everything for a save: take the
business's sequence row (select_for_update), write the Invoice, its Sale rows (through the same
sales.service.record_sales the manual flow uses) and the lines. If any step fails, the whole thing,
including the sequence bump, rolls back, so no number is burnt."""

from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from audit.log import log_action
from businesses.gst import resolve_gst_rate
from businesses.models import Business
from sales.models import Sale, SaleSource
from sales.service import MAX_LINES, business_today, record_sales, row_errors_from
from tabs.service import attach_invoice, parse_tab, refresh_tab

from .exceptions import GstRateMissing, GstSetupIncomplete, InvoiceValidationError
from .models import (
    DocumentType,
    GstInvoiceSequence,
    Invoice,
    InvoiceLine,
    InvoiceSequence,
    InvoiceStatus,
)
from .payment import log_paid, paid_fields, parse_payment, write_payment_lines
from .serializers import InvoiceCreateSerializer, InvoiceLineInputSerializer

CENT = Decimal("0.01")
ZERO = Decimal("0")
TOLERANCE = Decimal("0.01")
# v1 has no discounts: refuse them loudly instead of silently ignoring a number the owner typed.
_DISCOUNT_KEYS = ("discount", "discount_amount", "discount_pct")


def format_number(business_id: int, sequence_no: int) -> str:
    return f"EK_{business_id}_INV-{sequence_no:06d}"


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _flatten(errors: dict) -> dict:
    return {
        field: str(messages[0] if isinstance(messages, list) else messages)
        for field, messages in errors.items()
    }


def _clean_lines(business: Business, raw_lines) -> tuple[list[dict], list[dict], dict]:
    """Returns (cleaned lines, row errors, field errors for `lines` itself)."""
    if not isinstance(raw_lines, list) or not raw_lines:
        return [], [], {"lines": "Add at least one item to the bill."}
    if len(raw_lines) > MAX_LINES:
        return [], [], {"lines": f"A bill can have up to {MAX_LINES} items."}
    items = {item.id: item for item in business.sell_items.filter(active=True)}
    row_errors: list[dict] = []
    cleaned = []
    for index, row in enumerate(raw_lines, start=1):
        serializer = InvoiceLineInputSerializer(data=row)
        if not serializer.is_valid():
            row_errors.extend(row_errors_from(index, serializer.errors))
            continue
        data = serializer.validated_data
        item = items.get(data["sell_item"])
        if item is None:
            row_errors.append(
                {
                    "row": index,
                    "field": "sell_item",
                    "message": "Choose an item from this business.",
                }
            )
            continue
        rate = data.get("rate")
        if rate is None:
            rate = item.selling_price
        amount = _money(data["quantity"] * rate)
        sent = data.get("amount")
        if sent is not None and abs(sent - amount) > TOLERANCE:
            row_errors.append(
                {
                    "row": index,
                    "field": "amount",
                    "message": f"Amount should be {amount} (quantity x rate).",
                }
            )
            continue
        cleaned.append(
            {"sell_item": item, "quantity": data["quantity"], "rate": rate, "amount": amount}
        )
    return cleaned, row_errors, {}


COMPOSITION_NOTE = "Composition taxable person, not eligible to collect tax on supplies"
GST_NUMBER_MAX = 16
_GST_PREFIX = {DocumentType.TAX_INVOICE: "INV", DocumentType.BILL_OF_SUPPLY: "BOS"}


def financial_year(day) -> str:
    """ "26-27" for any date from 1 April 2026 to 31 March 2027."""
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start % 100:02d}-{(start + 1) % 100:02d}"


def _next_gst_number(business: Business, document_type: str, day) -> str:
    """INV/26-27/000001 or BOS/26-27/000001: consecutive per business, document type and financial
    year; taken inside the invoice's own transaction so a failed save burns no number."""
    year = financial_year(day)
    GstInvoiceSequence.objects.get_or_create(
        business=business, document_type=document_type, financial_year=year
    )
    row = GstInvoiceSequence.objects.select_for_update().get(
        business=business, document_type=document_type, financial_year=year
    )
    row.last_number += 1
    row.save(update_fields=["last_number"])
    number = f"{_GST_PREFIX[document_type]}/{year}/{row.last_number:06d}"
    if len(number) > GST_NUMBER_MAX:
        raise ValueError(
            f"GST invoice number {number!r} is longer than {GST_NUMBER_MAX} characters"
        )
    return number


def _next_sequence_no(business: Business) -> int:
    InvoiceSequence.objects.get_or_create(business=business)
    row = InvoiceSequence.objects.select_for_update().get(business=business)
    row.last_number += 1
    row.save(update_fields=["last_number"])
    return row.last_number


def create_invoice(*, business: Business, user, data) -> tuple[Invoice, bool]:
    """`data` is the raw request body. Returns (invoice, created); `created` is False when the same
    idempotency key was already used for this business, in which case nothing new is written."""
    field_errors: dict = {}
    header_serializer = InvoiceCreateSerializer(data=data)
    if not header_serializer.is_valid():
        field_errors.update(_flatten(header_serializer.errors))
    header = header_serializer.validated_data if not field_errors else {}

    key = header.get("idempotency_key") or None
    if key:
        existing = Invoice.objects.filter(business=business, idempotency_key=key).first()
        if existing:
            return existing, False

    for name in _DISCOUNT_KEYS:
        if name in data:
            field_errors[name] = "Discounts are not available on bills yet."

    # An optional payment object means "create this invoice as Paid"; anything wrong with it means
    # nothing at all is created.
    payment, payment_errors = parse_payment(business, data.get("payment"))
    field_errors.update(payment_errors)
    try:
        tab = parse_tab(business, data.get("tab"), payment)
    except InvoiceValidationError as exc:
        field_errors.update(exc.field_errors)
        tab = None

    sale_date = header.get("sale_date")
    if sale_date and sale_date > business_today(business):
        field_errors["sale_date"] = "Choose today or an earlier date."

    lines, row_errors, line_field_errors = _clean_lines(business, data.get("lines"))
    field_errors.update(line_field_errors)

    return create_invoice_from_lines(
        business=business,
        user=user,
        lines=lines,
        sale_date=sale_date,
        customer_name=header.get("customer_name", ""),
        customer_phone=header.get("customer_phone", ""),
        payment=payment,
        tab=tab,
        idempotency_key=key,
        client_totals={name: header.get(name) for name in ("subtotal", "tax_amount", "total")},
        field_errors=field_errors,
        row_errors=row_errors,
    )


def create_invoice_from_lines(
    *,
    business: Business,
    user,
    lines: list[dict],
    sale_date,
    customer_name: str = "",
    customer_phone: str = "",
    payment: dict | None = None,
    allow_balance: bool = True,
    tab: dict | None = None,
    idempotency_key: str | None = None,
    client_totals: dict | None = None,
    field_errors: dict | None = None,
    row_errors: list | None = None,
) -> tuple[Invoice, bool]:
    """The core of a save: GST/tax, totals, the invoice number, the Invoice, its Sale rows and lines.

    `lines` are already cleaned (`_clean_lines`: `sell_item`, `quantity`, `rate`, `amount`), `payment`
    is already parsed (`parse_payment`), `sale_date` is checked. `field_errors`/`row_errors` are any
    problems the caller already found; they are raised together with this function's own at the end,
    so nothing is written. It opens a plain `transaction.atomic()`, which nests as a savepoint when
    the caller is already inside one (an order's own transaction), so nothing commits early. The
    audit entries are ordinary rows written in the caller's transaction and roll back with it.
    `idempotency_key` is claimed by the unique constraint; on a race the winner is returned."""
    key = idempotency_key or None
    field_errors = dict(field_errors or {})
    row_errors = list(row_errors or [])
    header = client_totals or {}
    settings_row = business.settings
    subtotal = sum((line["amount"] for line in lines), start=ZERO)
    document_type = DocumentType.CUSTOMER_BILL
    gst_rate = None
    tax_summary: list = []
    if settings_row.gst_enabled:
        if not settings_row.bill_gstin.strip() or not settings_row.gst_registered_name.strip():
            raise GstSetupIncomplete()
        if settings_row.gst_composition:
            document_type = DocumentType.BILL_OF_SUPPLY
        else:
            document_type = DocumentType.TAX_INVOICE
            gst_rate = resolve_gst_rate(
                business, "food", None, sale_date or business_today(business)
            )
            if gst_rate["rate_percent"] is None:
                raise GstRateMissing()
    if document_type == DocumentType.TAX_INVOICE:
        # Every line is food at one rate, so there is one tax group. CGST and SGST are each half.
        tax_rate = gst_rate["rate_percent"]
        half = _money(subtotal * tax_rate / Decimal("2") / Decimal("100"))
        tax_amount = half * 2
        tax_summary = [
            {
                "rate": str(tax_rate),
                "taxable": str(subtotal),
                "cgst": str(half),
                "sgst": str(half),
            }
        ]
    elif document_type == DocumentType.BILL_OF_SUPPLY:
        tax_rate, tax_amount = ZERO, ZERO
    else:
        tax_rate = settings_row.invoice_tax_rate if settings_row.invoice_tax_enabled else ZERO
        tax_amount = _money(subtotal * tax_rate / Decimal("100"))
    total = subtotal + tax_amount

    if lines and not row_errors:
        for field, mine in (("subtotal", subtotal), ("tax_amount", tax_amount), ("total", total)):
            sent = header.get(field)
            if sent is not None and abs(sent - mine) > TOLERANCE:
                field_errors[field] = f"{field.replace('_', ' ').capitalize()} should be {mine}."

    if field_errors or row_errors:
        raise InvoiceValidationError(field_errors, row_errors)

    try:
        with transaction.atomic():
            sequence_no = _next_sequence_no(business)
            numbering_day = sale_date or business_today(business)
            gst_number = (
                _next_gst_number(business, document_type, numbering_day)
                if document_type != DocumentType.CUSTOMER_BILL
                else ""
            )
            gst_fields = (
                {
                    "document_type": document_type,
                    "gst_number": gst_number,
                    "seller_name": settings_row.gst_registered_name,
                    "seller_gstin": settings_row.bill_gstin,
                    "seller_state_code": settings_row.gst_state_code,
                    "seller_address": settings_row.bill_address,
                    "tax_summary": tax_summary,
                    "legal_note": COMPOSITION_NOTE
                    if document_type == DocumentType.BILL_OF_SUPPLY
                    else "",
                }
                if document_type != DocumentType.CUSTOMER_BILL
                else {}
            )
            # Claims the proof inside this transaction: if it was used meanwhile, everything
            # (including the number) rolls back.
            paid = paid_fields(business, user, payment) if payment else {}
            invoice = Invoice.objects.create(
                business=business,
                number=format_number(business.id, sequence_no),
                sequence_no=sequence_no,
                sale_date=sale_date,
                customer_name=customer_name,
                customer_phone=customer_phone,
                subtotal=subtotal,
                tax_rate=tax_rate,
                tax_amount=tax_amount,
                total=total,
                idempotency_key=key,
                created_by=user,
                **gst_fields,
                **paid,
            )
            if payment:
                # The payment lines (and the tip); a refusal here rolls the whole save back.
                write_payment_lines(
                    invoice=invoice,
                    business=business,
                    user=user,
                    payment=payment,
                    allow_balance=allow_balance,
                )
            if tab and not payment:
                # Guest tabs: the bill is saved unpaid on the guest's tab, inside this transaction.
                attach_invoice(invoice, tab)
            # Sale.amount is the line amount BEFORE tax: tax is never counted as sales.
            sales = record_sales(
                business=business,
                user=user,
                business_date=sale_date,
                lines=lines,
                source=SaleSource.INVOICE,
            )
            InvoiceLine.objects.bulk_create(
                [
                    InvoiceLine(
                        invoice=invoice,
                        sell_item=line["sell_item"],
                        name=line["sell_item"].name,
                        quantity=line["quantity"],
                        rate=line["rate"],
                        amount=line["amount"],
                        recorded_amount=line["amount"],
                        sale=sale,
                        position=position,
                        gst_rate=tax_rate if document_type == DocumentType.TAX_INVOICE else None,
                        sac_code=gst_rate["sac_code"]
                        if document_type == DocumentType.TAX_INVOICE
                        else "",
                    )
                    for position, (line, sale) in enumerate(zip(lines, sales, strict=True))
                ]
            )
    except IntegrityError:
        # A concurrent save with the same idempotency key won the race; this whole attempt (and its
        # number) rolled back, so hand back the winner.
        winner = (
            Invoice.objects.filter(business=business, idempotency_key=key).first() if key else None
        )
        if winner is None:
            raise
        return winner, False

    # One audit entry per invoice (not per line); sale_ids lists the rows it recorded.
    log_action(
        user=user,
        action="invoice.create",
        business=business,
        invoice_id=invoice.id,
        number=invoice.number,
        document_type=invoice.document_type,
        gst_number=invoice.gst_number,
        sale_date=str(sale_date),
        line_count=len(lines),
        subtotal=str(subtotal),
        tax_amount=str(tax_amount),
        total=str(total),
        sale_ids=[sale.id for sale in sales],
    )
    if payment:
        log_paid(user=user, invoice=invoice)
    return invoice, True


def void_invoice(*, invoice: Invoice, user, reason: str) -> Invoice:
    """Idempotent: an already-void invoice is returned unchanged (nothing re-reversed or re-logged)."""
    with transaction.atomic():
        locked = Invoice.objects.select_for_update().get(id=invoice.id)
        if locked.status == InvoiceStatus.VOID:
            return locked
        now = timezone.now()
        sale_ids = [
            sale_id
            for sale_id in locked.lines.values_list("sale_id", flat=True)
            if sale_id is not None
        ]
        Sale.objects.filter(id__in=sale_ids, is_deleted=False).update(
            is_deleted=True, deleted_by=user, deleted_at=now
        )
        locked.status = InvoiceStatus.VOID
        locked.voided_by = user
        locked.voided_at = now
        locked.void_reason = reason
        locked.save(update_fields=["status", "voided_by", "voided_at", "void_reason"])
        if locked.tab_id:
            refresh_tab(locked.tab)

    log_action(
        user=user,
        action="invoice.void",
        business=locked.business,
        invoice_id=locked.id,
        number=locked.number,
        document_type=locked.document_type,
        gst_number=locked.gst_number,
        reason=reason,
        sale_ids=sale_ids,
    )
    return locked
