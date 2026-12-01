"""Step 93: the Sales screen at order level. One order = one invoice (all its recorded lines), or one
manual "Record sales" save. Voided invoices are left out, and so are soft-deleted sale rows. No
customer phone or name is ever returned."""

from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.log import log_action
from businesses.models import Business
from businesses.permissions import require_permission
from invoices.models import DocumentType, Invoice, InvoiceLine, InvoiceStatus

from .models import Sale, SaleSource
from .service import business_today

ZERO = Decimal("0")


def _document(invoice: Invoice) -> str:
    if invoice.document_type == DocumentType.TAX_INVOICE:
        return "tax_invoice"
    if invoice.document_type == DocumentType.BILL_OF_SUPPLY:
        return "bill_of_supply"
    return "bill"


def _invoice_order(invoice: Invoice) -> dict | None:
    items = []
    for line in invoice.lines.all():
        sale = line.sale
        if line.kind != "item" or sale is None or sale.is_deleted:
            continue
        items.append(
            {"name": line.name, "quantity": str(sale.quantity), "amount": str(sale.amount)}
        )
    if not items:
        return None
    gst = invoice.document_type != DocumentType.CUSTOMER_BILL and invoice.gst_number
    return {
        "kind": "invoice",
        "id": invoice.id,
        "label": invoice.gst_number if gst else invoice.number,
        "time": invoice.created_at.isoformat(),
        "document": _document(invoice),
        "source": invoice.source,
        "payment_status": invoice.payment_status,
        "payment_mode": invoice.payment_mode,
        "payment_proof_attached": invoice.proof_id is not None,
        "total": str(invoice.total),
        "items": items,
        "sale_ids": [],
    }


def _manual_orders(business: Business, day: date) -> list[dict]:
    sales = (
        Sale.objects.filter(
            business=business, business_date=day, is_deleted=False, source=SaleSource.MANUAL
        )
        .select_related("sell_item")
        .order_by("created_at", "id")
    )
    groups: dict = {}
    for sale in sales:
        if sale.entry_group is not None:
            key = ("g", sale.entry_group)
        else:
            # Older rows: the same person and the same minute count as one entry.
            key = ("m", sale.recorded_by_id, sale.created_at.replace(second=0, microsecond=0))
        groups.setdefault(key, []).append(sale)
    orders = []
    for rows in groups.values():
        orders.append(
            {
                "kind": "manual",
                "id": f"m{rows[0].id}",
                "label": "Manual entry",
                "time": rows[0].created_at.isoformat(),
                "document": None,
                "source": None,
                "payment_status": None,
                "payment_mode": None,
                "payment_proof_attached": False,
                "total": str(sum((r.amount for r in rows), start=ZERO)),
                "items": [
                    {"name": r.sell_item.name, "quantity": str(r.quantity), "amount": str(r.amount)}
                    for r in rows
                ],
                "sale_ids": [r.id for r in rows],
            }
        )
    return orders


class SaleOrdersView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sales.view")
        raw = request.query_params.get("date")
        try:
            day = date.fromisoformat(raw) if raw else business_today(business)
        except ValueError:
            raise ValidationError({"date": "Use a date like 2026-05-31."}) from None

        invoices = (
            Invoice.objects.filter(business=business, sale_date=day, status=InvoiceStatus.POSTED)
            .select_related("proof")
            .prefetch_related(
                Prefetch(
                    "lines",
                    queryset=InvoiceLine.objects.select_related("sale").order_by("position", "id"),
                )
            )
        )
        orders = [o for o in (_invoice_order(inv) for inv in invoices) if o is not None]
        orders += _manual_orders(business, day)
        orders.sort(key=lambda o: o["time"], reverse=True)
        return Response({"date": day.isoformat(), "orders": orders})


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
