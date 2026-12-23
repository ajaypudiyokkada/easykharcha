"""Stock on hand for the Stock tab: the last counted quantity, plus what was bought since that
count, minus the wastage and the usage (what the recipes say was sold) since — the same estimate the
low-stock list uses (low_stock.estimated_stock_now), never below 0. The opening count is the source
of truth: it resets the number.

`on_hand_basis` says what the number rests on: "counted" (a count exists, purchases added on top),
"bought_only" (never counted, only purchases) or "none" (neither: nothing to show)."""

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from purchases.models import PurchaseLine

from .low_stock import estimated_stock_bought_only, estimated_stock_now

ZERO = Decimal("0")


def attach_on_hand(items, business=None) -> list:
    """Sets `stock_on_hand` and `on_hand_basis` on each item (already annotated with
    `last_counted_qty` / `last_counted_at` by `_with_last_count_info`). Returns the item list. With
    `business`, the number also has the wastage and usage since its count (or, never counted, since
    its first purchase) taken off."""
    items = list(items)
    if not items:
        return items
    later = timezone.now() + timedelta(days=1)
    lines = PurchaseLine.objects.filter(
        stock_item_id__in=[item.id for item in items], purchase__is_deleted=False
    ).values_list("stock_item_id", "quantity", "purchase__purchase_date_time")
    by_item: dict[int, list] = {}
    for item_id, quantity, bought_at in lines:
        by_item.setdefault(item_id, []).append((quantity, bought_at))
    for item in items:
        counted_at = getattr(item, "last_counted_at", None)
        counted_qty = getattr(item, "last_counted_qty", None)
        bought = ZERO
        for quantity, bought_at in by_item.get(item.id, []):
            if counted_at is None or bought_at > counted_at:
                bought += quantity
        if counted_qty is not None:
            item.stock_on_hand = counted_qty + bought
            if business is not None:
                # Everything bought since the count counts, even a purchase timed a little ahead.
                estimate = estimated_stock_now(business, item, as_of=later)
                if estimate is not None:
                    item.stock_on_hand = max(ZERO, estimate["estimate"])
            item.on_hand_basis = "counted"
        elif bought > ZERO:
            item.stock_on_hand = bought
            if business is not None:
                # Never counted: what was bought, less what the recipes used and what was wasted since.
                estimate = estimated_stock_bought_only(business, item, as_of=later)
                if estimate is not None:
                    item.stock_on_hand = estimate
            item.on_hand_basis = "bought_only"
        else:
            item.stock_on_hand = None
            item.on_hand_basis = "none"
    return items
