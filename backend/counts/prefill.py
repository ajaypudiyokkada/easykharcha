"""What an opening count starts from, item by item: that item's most recent counted quantity from ANY
count (opening, closing or a count-sheet import), plus the purchases made since that count, minus the
wastage recorded since that count (never below 0). An item that was never counted starts from 0 and
gets its purchases and wastage. Quantities are in each item's base unit, like every stored quantity.

"Since" means the same thing as in the Stock list's on-hand figure and the closing count's gap
(purchase date and time, wastage recorded-at, both after that item's own last count)."""

from dataclasses import dataclass
from decimal import Decimal

from purchases.models import PurchaseLine
from wastage.models import WastageEntry

from .models import CountLine, CountLineState, StockCount

ZERO = Decimal("0")
# Typed values go through a display unit (kg, L) and back: allow a thousandth of the base unit.
TOLERANCE = Decimal("0.001")


@dataclass
class OpeningPrefill:
    # The newest count of any kind: a draft started before it is stale.
    latest_count_id: int
    # item id -> (quantity to start from, wastage since its last count, bought since its last count)
    rows: dict[int, tuple[Decimal, Decimal, Decimal]]


def last_counts(business, item_ids) -> dict[int, tuple[Decimal, object]]:
    """item id -> (its most recent counted quantity, when that count was submitted). An item that
    was never counted (or only skipped) is absent."""
    found: dict[int, tuple[Decimal, object]] = {}
    lines = (
        CountLine.objects.filter(
            count__business=business,
            stock_item_id__in=list(item_ids),
            state=CountLineState.COUNTED,
            counted_qty__isnull=False,
        )
        .order_by("stock_item_id", "-count__submitted_at", "-id")
        .values("stock_item_id", "counted_qty", "count__submitted_at")
    )
    for line in lines:
        found.setdefault(line["stock_item_id"], (line["counted_qty"], line["count__submitted_at"]))
    return found


def opening_prefill(business, item_ids) -> OpeningPrefill | None:
    """None when nothing has ever been counted."""
    ids = list(item_ids)
    latest = StockCount.objects.filter(business=business).order_by("-submitted_at", "-id").first()
    if latest is None:
        return None
    last = last_counts(business, ids)
    if not last:
        return None

    # One query each, from the oldest "since" in play; each item is then cut at its own time.
    oldest = None if len(last) < len(ids) else min(at for _, at in last.values())
    wastage = WastageEntry.objects.filter(
        business=business, is_deleted=False, stock_item_id__in=ids
    )
    purchases = PurchaseLine.objects.filter(
        purchase__business=business, purchase__is_deleted=False, stock_item_id__in=ids
    )
    if oldest is not None:
        wastage = wastage.filter(recorded_at__gt=oldest)
        purchases = purchases.filter(purchase__purchase_date_time__gt=oldest)

    wasted: dict[int, Decimal] = {}
    for item_id, quantity, at in wastage.values_list("stock_item_id", "quantity", "recorded_at"):
        since = last.get(item_id, (None, None))[1]
        if since is None or at > since:
            wasted[item_id] = wasted.get(item_id, ZERO) + quantity
    bought: dict[int, Decimal] = {}
    for item_id, quantity, at in purchases.values_list(
        "stock_item_id", "quantity", "purchase__purchase_date_time"
    ):
        since = last.get(item_id, (None, None))[1]
        if since is None or at > since:
            bought[item_id] = bought.get(item_id, ZERO) + quantity

    rows = {}
    for item_id in ids:
        counted = last.get(item_id, (ZERO, None))[0]
        waste = wasted.get(item_id, ZERO)
        buy = bought.get(item_id, ZERO)
        rows[item_id] = (max(ZERO, counted - waste + buy), waste, buy)
    return OpeningPrefill(latest_count_id=latest.id, rows=rows)


def matches_prefill(prefill: OpeningPrefill | None, item_id: int, quantity) -> bool:
    """True when a counted quantity is the untouched prefilled value."""
    if prefill is None or quantity is None or item_id not in prefill.rows:
        return False
    return abs(Decimal(quantity) - prefill.rows[item_id][0]) <= TOLERANCE
