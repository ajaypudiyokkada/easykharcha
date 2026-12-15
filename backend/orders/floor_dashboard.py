"""The floor dashboard: every area with its tables in their grid cells and the running orders on
them, the counter / takeaway / delivery orders, and the top summary. Read-only; delivering a token
uses the existing floor endpoints. Needs Kitchen tokens on and floor.view."""

from decimal import Decimal

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .areas import serialize_table
from .models import Area, DiningTable, Order, OrderItemStatus, OrderStatus, TokenStatus
from .open_orders import running_total
from .views import _gate

# What a table is showing, most urgent first. "free" is a table with no running order.
RANK = {"bill_printed": 5, "ready": 4, "preparing": 3, "served": 2, "ordering": 1}


def _token_state(token) -> str | None:
    if token.status == TokenStatus.CANCELLED:
        return None
    if token.status == TokenStatus.OPEN:
        return "preparing"
    return "delivered" if token.delivered_at is not None else "ready"


def order_state(tokens: list[dict], bill_printed: bool, has_items: bool) -> str:
    states = {t["state"] for t in tokens}
    if not has_items or not states:
        return "ordering"
    if bill_printed:
        return "bill_printed"  # a printed bill shows whatever the kitchen is still doing
    if "ready" in states:
        return "ready"
    if "preparing" in states:
        return "preparing"
    return "served"


def _order_row(order: Order, now) -> dict:
    tokens = []
    token_state = {}
    for token in order.tokens.all():
        state = _token_state(token)
        token_state[token.id] = state
        if state is not None:
            tokens.append({"id": token.id, "display": token.display, "state": state})
    active = [i for i in order.items.all() if i.status == OrderItemStatus.ACTIVE]
    return {
        "id": order.id,
        "label": order.label,
        "order_type": order.order_type,
        "table_id": order.table_id,
        "opened_at": order.opened_at.isoformat(),
        "open_seconds": max(0, int((now - order.opened_at).total_seconds())),
        "items_count": str(sum((i.quantity for i in active), start=Decimal("0")).normalize()),
        "total": str(running_total(order)),
        "state": order_state(tokens, order.bill_printed_at is not None, bool(active)),
        "bill_printed": order.bill_printed_at is not None,
        "tokens": tokens,
        "items": [
            {
                "id": i.id,
                "name": i.name,
                "quantity": str(i.quantity.normalize()),
                "amount": str(i.rate * i.quantity),
                "token_display": next(
                    (t["display"] for t in tokens if i.token_id and t["id"] == i.token_id), None
                ),
                "state": token_state.get(i.token_id),
            }
            for i in active
        ],
    }


class FloorDashboardView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = _gate(request, business_id, "floor.view")
        now = timezone.now()
        areas = list(Area.objects.filter(business=business))
        tables = list(
            DiningTable.objects.filter(business=business, is_active=True).order_by(
                "row", "col", "id"
            )
        )
        orders = list(
            Order.objects.filter(business=business, status=OrderStatus.OPEN)
            .prefetch_related("items", "tokens")
            .order_by("opened_at", "id")
        )
        rows = [_order_row(order, now) for order in orders]
        table_ids = {t.id for t in tables}
        by_table: dict[int, list[dict]] = {}
        counter: list[dict] = []
        for row in rows:
            if row["table_id"] in table_ids:
                by_table.setdefault(row["table_id"], []).append(row)
            else:
                counter.append(row)

        first_area = areas[0].id if areas else None
        area_rows = {a.id: {"id": a.id, "name": a.name, "tables": []} for a in areas}
        for table in tables:
            target = table.area_id if table.area_id in area_rows else first_area
            if target is None:
                continue
            running = by_table.get(table.id, [])
            state = max((r["state"] for r in running), key=RANK.get, default="free")
            area_rows[target]["tables"].append(
                {**serialize_table(table), "state": state, "orders": running}
            )

        busy = sum(1 for t in tables if t.id in by_table)
        return Response(
            {
                "server_time": now.isoformat(),
                "areas": list(area_rows.values()),
                "counter": counter,
                "summary": {
                    "tables_total": len(tables),
                    "tables_busy": busy,
                    "running_orders": len(rows),
                    "running_total": str(
                        sum((Decimal(r["total"]) for r in rows), start=Decimal("0"))
                    ),
                    "ready_to_serve": sum(
                        1 for r in rows for t in r["tokens"] if t["state"] == "ready"
                    ),
                },
            }
        )


class OrderBillPrintedView(APIView):
    """Marks the running bill as printed (the card shows "Bill printed"). Adding items clears it."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, order_id):
        business = _gate(request, business_id, "floor.view")
        order = get_object_or_404(Order, id=order_id, business=business, status=OrderStatus.OPEN)
        order.bill_printed_at = timezone.now()
        order.save(update_fields=["bill_printed_at"])
        return Response({"order_id": order.id, "bill_printed": True})
