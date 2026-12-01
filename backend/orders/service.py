"""Orders and Kitchen Tokens: token numbering and the small token services (no HTTP yet). The two
add-on switches (kitchen_tokens_enabled, open_orders_enabled) are NOT checked here; endpoints do that."""

from datetime import date, datetime

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from businesses.models import Access, AccessRole, Business
from counts.business_day import business_date_for

from .models import (
    Order,
    OrderItem,
    OrderItemStatus,
    OrderStatus,
    Token,
    TokenSequence,
    TokenStatus,
)


def next_token_number(business: Business, now: datetime | None = None) -> tuple[date, int]:
    """Returns (business_day, number). The day follows the business's day_starts_hour, like stock
    counts, so 01:00 with day_starts_hour=5 still belongs to the previous business day. The counter
    row is locked (select_for_update; a real row lock on Postgres, and SQLite's IMMEDIATE write lock
    serialises it in dev), so two simultaneous requests never get the same number. Call inside the
    transaction that creates the Token, so a failed save burns no number."""
    day = business_date_for(business, now)
    TokenSequence.objects.get_or_create(business=business, business_day=day)
    row = TokenSequence.objects.select_for_update().get(business=business, business_day=day)
    row.last_number += 1
    row.save(update_fields=["last_number"])
    return day, row.last_number


def create_token_for_order(
    order: Order, items: list[OrderItem], created_by, is_addon: bool = False
) -> Token:
    """Sends `items` (active, not yet on a token, all on this open order) to the kitchen as one new
    token. Everything happens in one transaction (nests inside the caller's)."""
    if not items:
        raise ValueError("A token needs at least one item.")
    wanted = {item.id for item in items}
    with transaction.atomic():
        locked = Order.objects.select_for_update().get(id=order.id)
        if locked.status != OrderStatus.OPEN:
            raise ValueError("Items can only be sent to the kitchen on an open order.")
        rows = list(OrderItem.objects.select_for_update().filter(id__in=wanted))
        if len(rows) != len(wanted):
            raise ValueError("An item was not found.")
        for row in rows:
            if row.order_id != order.id:
                raise ValueError("An item belongs to a different order.")
            if row.status != OrderItemStatus.ACTIVE:
                raise ValueError("A cancelled item cannot be sent to the kitchen.")
            if row.token_id is not None:
                raise ValueError("An item is already on a token.")
        day, number = next_token_number(order.business)
        token = Token.objects.create(
            business=order.business,
            order=order,
            number=number,
            business_day=day,
            is_addon=is_addon,
            created_by=created_by,
        )
        OrderItem.objects.filter(id__in=wanted).update(token=token)
    return token


def close_token(token: Token, user) -> Token:
    """Marks the token Closed (the kitchen's "Done"). Idempotent: an already-closed token is returned
    unchanged. A cancelled token cannot be closed."""
    with transaction.atomic():
        locked = Token.objects.select_for_update().get(id=token.id)
        if locked.status == TokenStatus.CLOSED:
            return locked
        if locked.status != TokenStatus.OPEN:
            raise ValueError("Only an open token can be closed.")
        locked.status = TokenStatus.CLOSED
        locked.closed_at = timezone.now()
        locked.closed_by = user
        locked.save(update_fields=["status", "closed_at", "closed_by"])
    return locked


def reopen_token(token: Token, user) -> Token:
    """Puts a Closed token back to Open. Only the business's Owner or Manager may do this. Allowed while
    the order is open or closed; refused only when the order was cancelled."""
    access = Access.objects.filter(user=user, business_id=token.business_id).first()
    if access is None or access.role not in (AccessRole.OWNER, AccessRole.MANAGER):
        raise PermissionDenied()
    with transaction.atomic():
        locked = Token.objects.select_for_update().get(id=token.id)
        if locked.status == TokenStatus.OPEN:
            return locked
        if locked.status != TokenStatus.CLOSED:
            raise ValueError("Only a closed token can be reopened.")
        if Order.objects.get(id=locked.order_id).status == OrderStatus.CANCELLED:
            raise ValueError("This order was cancelled, so its token can't be reopened.")
        locked.status = TokenStatus.OPEN
        locked.closed_at = None
        locked.closed_by = None
        locked.save(update_fields=["status", "closed_at", "closed_by"])
    return locked
