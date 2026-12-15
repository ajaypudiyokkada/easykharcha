"""Step 6c: the Floor, front of house. What is preparing, what is ready to deliver, and what was
just handed over. Every endpoint needs the add-on switch on (the plain Kitchen-off 403)."""

from datetime import timedelta

from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from businesses.models import Business
from businesses.permissions import require_permission

from .exceptions import OrderRuleError
from .models import Order, OrderItemStatus, OrderMode, OrderStatus, Token, TokenStatus
from .service import mark_token_delivered, undeliver_token
from .views import _require_kitchen_on

HANDED_OVER_MINUTES = 20


def _gate(request, business_id, permission: str) -> Business:
    business = get_object_or_404(Business, id=business_id)
    require_permission(business, request.user, permission)
    _require_kitchen_on(business)
    return business


def _token_status(token: Token) -> str:
    if token.status == TokenStatus.OPEN:
        return "preparing"
    return "delivered" if token.delivered_at is not None else "ready"


def _total(order: Order) -> str:
    if order.invoice is not None:
        return str(order.invoice.total)
    total = sum(
        (i.rate * i.quantity for i in order.items.all() if i.status == OrderItemStatus.ACTIVE),
        start=0,
    )
    return str(total)


def _state(token: Token, **extra) -> dict:
    return {
        "id": token.id,
        "display": token.display,
        "status": _token_status(token),
        "delivered_at": token.delivered_at.isoformat() if token.delivered_at else None,
        "delivered_by_name": token.delivered_by.name if token.delivered_by else None,
        **extra,
    }


class FloorView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = _gate(request, business_id, "floor.view")
        now = timezone.now()
        cutoff = now - timedelta(minutes=HANDED_OVER_MINUTES)
        live = Q(tokens__status=TokenStatus.OPEN) | Q(
            tokens__status=TokenStatus.CLOSED, tokens__delivered_at__isnull=True
        )
        recent = Q(tokens__delivered_at__gte=cutoff)
        orders = (
            Order.objects.filter(business=business)
            .filter(live | recent)
            .distinct()
            .select_related("invoice")
            .prefetch_related("tokens__delivered_by", "items")
        )
        rows = []
        for order in orders:
            tokens = [t for t in order.tokens.all() if t.status != TokenStatus.CANCELLED]
            if not tokens:
                continue
            statuses = {_token_status(t) for t in tokens}
            if "ready" in statuses:
                group = "ready"
            elif "preparing" in statuses:
                group = "preparing"
            else:
                latest = max(t.delivered_at for t in tokens)
                if latest < cutoff:
                    continue
                group = "delivered"
            ready_since = min(
                (t.closed_at for t in tokens if _token_status(t) == "ready" and t.closed_at),
                default=None,
            )
            rows.append(
                {
                    "id": order.id,
                    "label": order.label,
                    "order_type": order.order_type,
                    "mode": order.mode,
                    "total": _total(order),
                    "invoice_id": order.invoice_id,
                    "invoice_number": order.invoice.number if order.invoice else None,
                    "created_at": order.opened_at.isoformat(),
                    "group": group,
                    "tokens": [
                        {
                            "id": t.id,
                            "display": t.display,
                            "status": _token_status(t),
                            "ready_since": t.closed_at.isoformat() if t.closed_at else None,
                            "delivered_at": t.delivered_at.isoformat() if t.delivered_at else None,
                            "delivered_by_name": t.delivered_by.name if t.delivered_by else None,
                        }
                        for t in tokens
                    ],
                    "_sort": (ready_since or order.opened_at, order.id),
                }
            )
        # Oldest ready first; preparing and handed-over orders follow their own natural order.
        rows.sort(key=lambda r: r["_sort"])
        for r in rows:
            del r["_sort"]
        return Response({"server_time": now.isoformat(), "orders": rows})


class FloorCountView(APIView):
    """For the nav: the number of Ready (Done, not yet delivered) tokens, for the "An order is ready"
    notice, and the number of running orders (what Floor lists), which is the badge."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = _gate(request, business_id, "floor.view")
        # Ready to serve: a Done token not yet delivered, on an order that is still open or was paid
        # up front. A token left on an order that was billed later or cancelled is not waiting.
        ready = (
            Token.objects.filter(
                business=business, status=TokenStatus.CLOSED, delivered_at__isnull=True
            )
            .filter(Q(order__status=OrderStatus.OPEN) | Q(order__mode=OrderMode.PREPAID))
            .count()
        )
        running = Order.objects.filter(business=business, status=OrderStatus.OPEN).count()
        return Response({"ready": ready, "running": running})


class FloorDeliverView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, token_id):
        business = _gate(request, business_id, "orders.deliver")
        token = get_object_or_404(Token, id=token_id, business=business)
        try:
            delivered, already = mark_token_delivered(token, request.user)
        except ValueError as exc:
            raise OrderRuleError(str(exc)) from None
        delivered = Token.objects.select_related("delivered_by").get(id=delivered.id)
        return Response(_state(delivered, already_delivered=already))


class FloorUndeliverView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, token_id):
        business = _gate(request, business_id, "orders.deliver")
        token = get_object_or_404(Token, id=token_id, business=business)
        undone = undeliver_token(token, request.user)
        undone = Token.objects.select_related("delivered_by").get(id=undone.id)
        return Response(_state(undone))
