"""Step 2: the prepaid order endpoint and the Kitchen endpoints. Every one needs the business's
kitchen_tokens_enabled switch on (plain 403 message otherwise); the permission is checked first, so a
person with no access still just gets Forbidden."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from businesses.models import Business
from businesses.permissions import require_permission
from businesses.plans import require_feature
from counts.business_day import business_date_for

from .exceptions import KitchenOff, OrderRuleError
from .models import KitchenNotice, Token, TokenStatus
from .prepaid import create_prepaid_order
from .service import close_token, reopen_token

TOKEN_RELATED = ("order", "order__invoice", "closed_by", "created_by")


def _require_kitchen_on(business: Business) -> None:
    if not business.settings.kitchen_tokens_enabled:
        raise KitchenOff()
    # Pricing step 1: the add-on also needs a plan that includes it (data already saved stays).
    require_feature(business, "kitchen", "Kitchen tokens, Floor and tables")


def _gate(request, business_id, permission: str) -> Business:
    business = get_object_or_404(Business, id=business_id)
    require_permission(business, request.user, permission)
    _require_kitchen_on(business)
    return business


def _paid_flag(token: Token) -> str:
    invoice = token.order.invoice
    return "paid" if invoice is not None and invoice.payment_status == "paid" else "unpaid"


def _minutes(start, end) -> float:
    return round((end - start).total_seconds() / 60, 1)


def _name(user) -> str | None:
    return user.name if user is not None else None


def _token_row(token: Token, now) -> dict:
    return {
        "id": token.id,
        "display": token.display,
        "order_id": token.order_id,
        "order_label": token.order.label,
        "order_type": token.order.order_type,
        "is_addon": token.is_addon,
        "business_day": token.business_day.isoformat(),
        "status": token.status,
        "items": [
            {"name": item.name, "quantity": str(item.quantity), "note": item.note}
            for item in token.items.all()
            if item.status == "active"
        ],
        "created_at": token.created_at.isoformat(),
        "age_seconds": max(0, int((now - token.created_at).total_seconds())),
        "payment": _paid_flag(token),
    }


def _state(token: Token, **extra) -> dict:
    return {
        "id": token.id,
        "display": token.display,
        "status": token.status,
        "closed_at": token.closed_at.isoformat() if token.closed_at else None,
        "closed_by_name": _name(token.closed_by),
        **extra,
    }


class PrepaidOrderView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sales.create")
        _require_kitchen_on(business)
        result = create_prepaid_order(business=business, user=request.user, data=request.data)
        order, invoice, token = result["order"], result["invoice"], result["token"]
        body = {
            "order_id": order.id,
            "invoice_id": invoice.id,
            "invoice_number": invoice.number,
            "token_id": token.id,
            "token_display": token.display,
            "token_business_day": token.business_day.isoformat(),
            "order_label": order.label,
        }
        return Response(body, status=201 if result["created"] else 200)


class KitchenTokenListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = _gate(request, business_id, "kitchen.use")
        if request.query_params.get("status", "open") != "open":
            raise OrderRuleError("Use status=open.")
        now = timezone.now()
        tokens = (
            Token.objects.filter(business=business, status=TokenStatus.OPEN)
            .select_related(*TOKEN_RELATED)
            .prefetch_related("items")
            .order_by("created_at", "id")
        )
        settings_row = business.settings
        # Tokens still open from an earlier business day (a bill that was never closed out) do not sit
        # on today's board: they come back separately, with their day, so the cook can clear them.
        today = business_date_for(business)
        todays = [t for t in tokens if t.business_day == today]
        earlier = [t for t in tokens if t.business_day != today]
        return Response(
            {
                "server_time": now.isoformat(),
                "amber_minutes": settings_row.wait_amber_minutes,
                "red_minutes": settings_row.wait_red_minutes,
                "tokens": [_token_row(token, now) for token in todays],
                "earlier": [_token_row(token, now) for token in earlier],
                "notices": [
                    {
                        "id": n.id,
                        "text": n.text,
                        "detail": n.detail,
                        "created_at": n.created_at.isoformat(),
                    }
                    for n in KitchenNotice.objects.filter(
                        business=business, dismissed_at__isnull=True
                    ).order_by("-created_at", "-id")
                ],
            }
        )


class KitchenCountView(APIView):
    """Just the open-token count, for the nav badge: one indexed COUNT, nothing else."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = _gate(request, business_id, "kitchen.use")
        count = Token.objects.filter(
            business=business, status=TokenStatus.OPEN, business_day=business_date_for(business)
        ).count()
        return Response({"open": count})


class KitchenTokenCloseView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, token_id):
        business = _gate(request, business_id, "kitchen.use")
        token = get_object_or_404(Token, id=token_id, business=business)
        if token.status == TokenStatus.CLOSED:
            token = Token.objects.select_related("closed_by").get(id=token.id)
            return Response(_state(token, already_closed=True))
        try:
            closed = close_token(token, request.user)
        except ValueError as exc:
            raise OrderRuleError(str(exc)) from None
        closed = Token.objects.select_related("closed_by").get(id=closed.id)
        return Response(_state(closed, already_closed=False))


class KitchenTokenReopenView(APIView):
    """Owner and Manager only (the service checks the role)."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, token_id):
        business = _gate(request, business_id, "kitchen.use")
        token = get_object_or_404(Token, id=token_id, business=business)
        try:
            reopened = reopen_token(token, request.user)
        except ValueError as exc:
            raise OrderRuleError(str(exc)) from None
        return Response(_state(reopened))


class KitchenClosedTodayView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = _gate(request, business_id, "kitchen.use")
        tz = ZoneInfo(business.timezone)
        day = business_date_for(business)
        start = datetime.combine(day, time(business.settings.day_starts_hour), tzinfo=tz)
        tokens = list(
            Token.objects.filter(
                business=business,
                status=TokenStatus.CLOSED,
                closed_at__gte=start,
                closed_at__lt=start + timedelta(days=1),
            )
            .select_related("order", "closed_by")
            .order_by("-closed_at", "-id")
        )
        rows = [
            {
                "id": token.id,
                "display": token.display,
                "order_label": token.order.label,
                "closed_at": token.closed_at.isoformat(),
                "minutes_taken": _minutes(token.created_at, token.closed_at),
                "closed_by_name": _name(token.closed_by),
            }
            for token in tokens
        ]
        average = round(sum(r["minutes_taken"] for r in rows) / len(rows), 1) if rows else None
        return Response(
            {
                "business_day": day.isoformat(),
                "count": len(rows),
                "average_minutes": average,
                "tokens": rows,
            }
        )
