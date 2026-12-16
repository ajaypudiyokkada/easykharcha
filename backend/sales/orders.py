"""Step 93: the Sales screen for one day, in two shapes from the same rows: a per-dish daily summary
and a per-order (invoice-wise) list. One order = one invoice, or one manual "Record sales" save.
Everything is built from the day's live Sale rows, so voided invoices (their rows are soft-deleted)
and deleted entries never appear. No customer phone or name is ever returned. Amounts are before
tax, as on every Sales number."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.log import log_action
from businesses.models import Business
from businesses.permissions import require_permission
from invoices.models import DocumentType, Invoice, InvoicePayment, InvoiceStatus
from invoices.payment import balance_due, derived_mode
from orders.info import order_info

from .models import Sale, SaleSource
from .service import business_today

ZERO = Decimal("0")


def _document(invoice: Invoice) -> str:
    if invoice.document_type == DocumentType.TAX_INVOICE:
        return "tax_invoice"
    if invoice.document_type == DocumentType.BILL_OF_SUPPLY:
        return "bill_of_supply"
    return "bill"


def _invoice_of(sale: Sale) -> Invoice | None:
    line = getattr(sale, "invoice_line", None)
    return line.invoice if line is not None else None


def _new_order(sale: Sale, invoice: Invoice | None) -> dict:
    if invoice is not None:
        gst = invoice.document_type != DocumentType.CUSTOMER_BILL and invoice.gst_number
        return {
            "kind": "invoice",
            "id": invoice.id,
            "label": invoice.gst_number if gst else invoice.number,
            "time": invoice.created_at.isoformat(),
            "document": _document(invoice),
            "source": invoice.source,
            "payment_status": invoice.payment_status,
            "payment_mode": derived_mode(invoice),
            "payment_proof_attached": any(p.proof_id for p in invoice.payments.all()),
            "payments": [
                {"mode": p.mode, "amount": str(p.amount), "payer_name": p.payer_name}
                for p in invoice.payments.all()
            ],
            "tip_amount": str(invoice.tip_amount),
            "balance_due": str(balance_due(invoice)),
            "total": str(invoice.total),
            "items": [],
            "sale_ids": [],
            **order_info(invoice),
        }
    return {
        "kind": "manual",
        "id": f"m{sale.id}",
        "label": "Manual entry",
        "time": sale.created_at.isoformat(),
        "document": None,
        "source": None,
        "payment_status": None,
        "payment_mode": None,
        "payment_proof_attached": False,
        "total": "0",
        "items": [],
        "sale_ids": [],
        "order_id": None,
        "order_label": None,
        "tokens": [],
    }


def _money_summary(business: Business, day: date) -> dict:
    """What was actually paid on this day's bills (Step P1), from the payment lines: money received by
    mode (it includes any tax, unlike the revenue figures), the cash kept in the drawer (cash received
    minus change, or the amount when no cash received was noted), and tips, which are NOT revenue."""
    # Collected money counts on the day each payment line was RECORDED (a payment taken today for an
    # old bill is today's cash), in the business's own time zone.
    zone = ZoneInfo(business.timezone or "Asia/Kolkata")
    start = datetime.combine(day, time.min, tzinfo=zone)
    lines = InvoicePayment.objects.filter(
        invoice__business=business,
        invoice__status=InvoiceStatus.POSTED,
        created_at__gte=start,
        created_at__lt=start + timedelta(days=1),
    )
    by_mode: dict[str, Decimal] = {}
    cash_kept = ZERO
    for line in lines:
        by_mode[line.mode] = by_mode.get(line.mode, ZERO) + line.amount
        # Cash kept = the cash received on cash lines (or the amount when none was noted) minus ALL
        # the change given back, on any line: change always leaves the cash drawer.
        if line.mode == "cash":
            cash_kept += line.cash_received if line.cash_received is not None else line.amount
        cash_kept -= line.change_given
    tips = Invoice.objects.filter(
        business=business, sale_date=day, status=InvoiceStatus.POSTED
    ).aggregate(t=Sum("tip_amount"))["t"]
    # Dues outstanding: what is still owed on every unvoided invoice (revenue still counts the full
    # invoice total on its sale date).
    billed = Invoice.objects.filter(business=business, status=InvoiceStatus.POSTED).aggregate(
        t=Sum("total")
    )["t"]
    received = InvoicePayment.objects.filter(
        invoice__business=business, invoice__status=InvoiceStatus.POSTED
    ).aggregate(t=Sum("amount"))["t"]
    return {
        "dues_outstanding": str(max((billed or ZERO) - (received or ZERO), ZERO)),
        "payments_by_mode": {mode: str(total) for mode, total in by_mode.items()},
        "cash_kept": str(cash_kept),
        "tips_total": str(tips or ZERO),
    }


def build_day(business: Business, day: date) -> dict:
    sales = list(
        Sale.objects.filter(business=business, business_date=day, is_deleted=False)
        .select_related("sell_item", "invoice_line__invoice__order")
        .prefetch_related("invoice_line__invoice__order__tokens", "invoice_line__invoice__payments")
        .order_by("created_at", "id")
    )
    orders: dict = {}
    dishes: dict = {}
    unpaid_total = ZERO
    for sale in sales:
        invoice = _invoice_of(sale)
        if invoice is not None and invoice.status != InvoiceStatus.POSTED:
            continue
        if invoice is not None and invoice.payment_status in ("unpaid", "on_tab"):
            unpaid_total += sale.amount
        if invoice is not None:
            key = ("i", invoice.id)
        elif sale.entry_group is not None:
            key = ("g", sale.entry_group)
        else:
            # Older manual rows: the same person and the same minute count as one entry.
            key = ("m", sale.recorded_by_id, sale.created_at.replace(second=0, microsecond=0))
        order = orders.get(key)
        if order is None:
            order = orders[key] = _new_order(sale, invoice)
        order["items"].append(
            {
                "sell_item_id": sale.sell_item_id,
                "name": sale.sell_item.name,
                "quantity": sale.quantity,
                "amount": sale.amount,
            }
        )
        if invoice is None:
            order["sale_ids"].append(sale.id)
            order["total"] = Decimal(order["total"]) + sale.amount

        dish = dishes.setdefault(
            sale.sell_item_id,
            {"name": sale.sell_item.name, "quantity": ZERO, "amount": ZERO, "by_order": {}},
        )
        dish["quantity"] += sale.quantity
        dish["amount"] += sale.amount
        part = dish["by_order"].setdefault(key, {"quantity": ZERO, "amount": ZERO})
        part["quantity"] += sale.quantity
        part["amount"] += sale.amount

    items = []
    for sell_item_id, dish in dishes.items():
        contributions = []
        for key, part in dish["by_order"].items():
            order = orders[key]
            contributions.append(
                {
                    "order_kind": order["kind"],
                    "order_id": order["id"],
                    "label": order["label"],
                    "time": order["time"],
                    "quantity": str(part["quantity"]),
                    "amount": str(part["amount"]),
                }
            )
        contributions.sort(key=lambda c: c["time"], reverse=True)
        items.append(
            {
                "sell_item_id": sell_item_id,
                "name": dish["name"],
                "quantity": str(dish["quantity"]),
                "amount": str(dish["amount"]),
                "orders_count": len(contributions),
                "contributions": contributions,
            }
        )
    items.sort(key=lambda row: Decimal(row["amount"]), reverse=True)

    order_list = list(orders.values())
    for order in order_list:
        order["total"] = str(order["total"])
        for item in order["items"]:
            item["quantity"] = str(item["quantity"])
            item["amount"] = str(item["amount"])
    order_list.sort(key=lambda o: o["time"], reverse=True)

    day_qs = Sale.objects.filter(business=business, business_date=day, is_deleted=False)
    last_sale = (
        Sale.objects.filter(business=business, is_deleted=False)
        .order_by("-created_at", "-id")
        .first()
    )
    return {
        "date": day.isoformat(),
        "summary": {
            "sales_total": str(day_qs.aggregate(t=Sum("amount"))["t"] or ZERO),
            "items_sold": str(day_qs.aggregate(t=Sum("quantity"))["t"] or ZERO),
            "last_update": last_sale.created_at.isoformat() if last_sale else None,
            # Home's Sales card: how many invoices and manual entries make up the total, and how much
            # of it (before tax, like every Sales number) is on invoices not yet paid.
            "invoices": sum(1 for o in order_list if o["kind"] == "invoice"),
            "manual_entries": sum(1 for o in order_list if o["kind"] == "manual"),
            "unpaid_total": str(unpaid_total),
            **_money_summary(business, day),
        },
        "items": items,
        "orders": order_list,
    }


class SaleDayView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sales.view")
        raw = request.query_params.get("date")
        try:
            day = date.fromisoformat(raw) if raw else business_today(business)
        except ValueError:
            raise ValidationError({"date": "Use a date like 2026-05-31."}) from None
        return Response(build_day(business, day))


class SaleOrdersDeleteView(APIView):
    """Deletes one manual entry (all its rows, atomically). Invoices are never deleted here: an
    invoice is voided from its own screen."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sales.delete")
        ids = request.data.get("sale_ids")
        if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
            raise ValidationError({"sale_ids": "Choose the entry to delete."})
        with transaction.atomic():
            rows = list(
                Sale.objects.select_for_update().filter(
                    id__in=ids, business=business, is_deleted=False, source=SaleSource.MANUAL
                )
            )
            if len(rows) != len(set(ids)):
                raise ValidationError({"sale_ids": "This entry can't be deleted."})
            now = timezone.now()
            for row in rows:
                row.is_deleted = True
                row.deleted_by = request.user
                row.deleted_at = now
                row.save(update_fields=["is_deleted", "deleted_by", "deleted_at"])
        log_action(
            user=request.user,
            action="sale.delete",
            business=business,
            sale_ids=[r.id for r in rows],
            amount=str(sum((r.amount for r in rows), start=ZERO)),
        )
        return Response(status=204)
