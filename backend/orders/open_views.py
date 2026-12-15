"""Open orders over HTTP: create, running list, add items, cancel an item or the order, settle, and
dismissing a Kitchen notice. Every one needs the Kitchen-tokens switch and plan (like the prepaid
endpoint); the permission is checked first."""

from decimal import Decimal

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from businesses.models import Business
from businesses.permissions import access_or_403, permissions_for

from .models import KitchenNotice, Order, OrderItemStatus, OrderStatus
from .open_orders import (
    add_items,
    cancel_item,
    cancel_order,
    create_open_order,
    running_total,
    settle_order,
)
from .views import _gate, _require_kitchen_on


def _qty(value) -> str:
    text = format(value.normalize(), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _sent(order: Order, token, created: bool) -> tuple[dict, int]:
    body = {
        "order_id": order.id,
        "order_label": order.label,
        "token_id": token.id,
        "token_display": token.display,
        "token_business_day": token.business_day.isoformat(),
        "order_total": str(running_total(Order.objects.prefetch_related("items").get(id=order.id))),
    }
    return body, 201 if created else 200


def _order_for(request, business_id, order_id, permission: str) -> tuple[Business, Order]:
    business = _gate(request, business_id, permission)
    order = get_object_or_404(Order, id=order_id, business=business)
    return business, order


class OpenOrdersView(APIView):
    """GET: the running (open) orders. POST: a new open order and its first token."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        access = access_or_403(business, request.user)
        if not {"orders.open", "sales.view", "floor.view"} & permissions_for(access):
            raise PermissionDenied()
        _require_kitchen_on(business)
        now = timezone.now()
        orders = (
            Order.objects.filter(business=business, status=OrderStatus.OPEN)
            .prefetch_related("items", "tokens")
            .order_by("opened_at", "id")
        )
        rows = []
        for order in orders:
            active = [i for i in order.items.all() if i.status == OrderItemStatus.ACTIVE]
            rows.append(
                {
                    "id": order.id,
                    "label": order.label,
                    "order_type": order.order_type,
                    "opened_at": order.opened_at.isoformat(),
                    "open_seconds": max(0, int((now - order.opened_at).total_seconds())),
                    "items_count": _qty(sum((i.quantity for i in active), start=Decimal("0"))),
                    "total": str(running_total(order)),
                    "tokens_in_kitchen": sum(1 for t in order.tokens.all() if t.status == "open"),
                }
            )
        return Response(
            {
                "orders": rows,
                "total": str(sum((running_total(o) for o in orders), start=Decimal("0"))),
            }
        )

    def post(self, request, business_id):
        business = _gate(request, business_id, "orders.open")
        result = create_open_order(business=business, user=request.user, data=request.data)
        body, status = _sent(result["order"], result["token"], result["created"])
        return Response(body, status=status)


class OrderAddItemsView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, order_id):
        business, order = _order_for(request, business_id, order_id, "orders.open")
        result = add_items(business=business, user=request.user, order=order, data=request.data)
        body, status = _sent(result["order"], result["token"], result["created"])
        return Response(body, status=status)


class OrderItemCancelView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, order_id, item_id):
        business, order = _order_for(request, business_id, order_id, "orders.cancel")
        item = cancel_item(
            business=business, user=request.user, order=order, item_id=item_id, data=request.data
        )
        return Response({"order_id": order.id, "item_id": item.id, "status": item.status})


class OrderCancelView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, order_id):
        business, order = _order_for(request, business_id, order_id, "orders.cancel")
        cancelled = cancel_order(
            business=business, user=request.user, order=order, data=request.data
        )
        return Response({"order_id": cancelled.id, "status": cancelled.status})


class OrderSettleView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, order_id):
        business, order = _order_for(request, business_id, order_id, "orders.settle")
        result = settle_order(business=business, user=request.user, order=order, data=request.data)
        invoice = result["invoice"]
        body = {
            "order_id": result["order"].id,
            "order_label": result["order"].label,
            "invoice_id": invoice.id,
            "invoice_number": invoice.number,
        }
        return Response(body, status=201 if result["created"] else 200)


class KitchenNoticeDismissView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, notice_id):
        business = _gate(request, business_id, "kitchen.use")
        notice = get_object_or_404(KitchenNotice, id=notice_id, business=business)
        if notice.dismissed_at is None:
            notice.dismissed_at = timezone.now()
            notice.dismissed_by = request.user
            notice.save(update_fields=["dismissed_at", "dismissed_by"])
        return Response({"id": notice.id, "dismissed": True})
