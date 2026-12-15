"""Stock on hand for the Stock tab: the last counted quantity plus everything bought since that
count. Deliberately no usage, wastage or gap maths (that is the low-stock estimate's job, see
low_stock.py): this is the plain number an owner expects to see after buying.

`on_hand_basis` says what the number rests on: "counted" (a count exists, purchases added on top),
"bought_only" (never counted, only purchases) or "none" (neither: nothing to show)."""

from decimal import Decimal

from purchases.models import PurchaseLine

ZERO = Decimal("0")


def attach_on_hand(items) -> list:
    """Sets `stock_on_hand` and `on_hand_basis` on each item (already annotated with
    `last_counted_qty` / `last_counted_at` by `_with_last_count_info`). Returns the item list."""
    items = list(items)
    if not items:
        return items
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
            item.on_hand_basis = "counted"
        elif bought > ZERO:
            item.stock_on_hand = bought
            item.on_hand_basis = "bought_only"
        else:
            item.stock_on_hand = None
            item.on_hand_basis = "none"
    return items
