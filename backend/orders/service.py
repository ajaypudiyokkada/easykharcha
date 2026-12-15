"""Orders and Kitchen Tokens: token numbering and the small token services (no HTTP yet). The two
add-on switches (kitchen_tokens_enabled, open_orders_enabled) are NOT checked here; endpoints do that."""

from datetime import date, datetime, timedelta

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

UNDO_SECONDS = 60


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
    order: Order,
    items: list[OrderItem],
    created_by,
    is_addon: bool = False,
    idempotency_key: str | None = None,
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
            idempotency_key=idempotency_key,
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
    """Puts a Closed token back to Open. The Owner or a Manager may do this any time; the person who
    closed it may undo it within UNDO_SECONDS (the Kitchen board's Undo). Allowed while the order is
    open or closed; refused only when the order was cancelled."""
    access = Access.objects.filter(user=user, business_id=token.business_id).first()
    if access is None:
        raise PermissionDenied()
    with transaction.atomic():
        locked = Token.objects.select_for_update().get(id=token.id)
        if access.role not in (AccessRole.OWNER, AccessRole.MANAGER):
            own_recent = (
                locked.status == TokenStatus.CLOSED
                and locked.closed_by_id == user.id
                and locked.closed_at is not None
                and timezone.now() - locked.closed_at <= timedelta(seconds=UNDO_SECONDS)
            )
            if not own_recent:
                raise PermissionDenied()
        if locked.status == TokenStatus.OPEN:
            return locked
        if locked.status != TokenStatus.CLOSED:
            raise ValueError("Only a closed token can be reopened.")
        if Order.objects.get(id=locked.order_id).status == OrderStatus.CANCELLED:
            raise ValueError("This order was cancelled, so its token can't be reopened.")
        locked.status = TokenStatus.OPEN
        locked.closed_at = None
        locked.closed_by = None
        # A token back in the kitchen is no longer delivered.
        locked.delivered_at = None
        locked.delivered_by = None
        locked.save(
            update_fields=["status", "closed_at", "closed_by", "delivered_at", "delivered_by"]
        )
    return locked


def mark_token_delivered(token: Token, user) -> tuple[Token, bool]:
    """Front of house: the finished (Closed) token reached the customer. Returns (token, already);
    `already` is True when it was delivered before, and nothing changes. Only a Done token can be
    delivered; a cancelled one cannot."""
    with transaction.atomic():
        locked = Token.objects.select_for_update().get(id=token.id)
        if locked.delivered_at is not None:
            return locked, True
        if locked.status == TokenStatus.CANCELLED:
            raise ValueError("This token was cancelled, so it cannot be delivered.")
        if locked.status != TokenStatus.CLOSED:
            raise ValueError("The kitchen has not marked this order done yet.")
        locked.delivered_at = timezone.now()
        locked.delivered_by = user
        locked.save(update_fields=["delivered_at", "delivered_by"])
    return locked, False


def undeliver_token(token: Token, user) -> Token:
    """Takes a delivered token back to Ready. The person who delivered it may do so within
    UNDO_SECONDS; the Owner or a Manager any time."""
    access = Access.objects.filter(user=user, business_id=token.business_id).first()
    if access is None:
        raise PermissionDenied()
    with transaction.atomic():
        locked = Token.objects.select_for_update().get(id=token.id)
        if access.role not in (AccessRole.OWNER, AccessRole.MANAGER):
            own_recent = (
                locked.delivered_by_id == user.id
                and locked.delivered_at is not None
                and timezone.now() - locked.delivered_at <= timedelta(seconds=UNDO_SECONDS)
            )
            if not own_recent:
                raise PermissionDenied()
        if locked.delivered_at is None:
            return locked
        locked.delivered_at = None
        locked.delivered_by = None
        locked.save(update_fields=["delivered_at", "delivered_by"])
    return locked
