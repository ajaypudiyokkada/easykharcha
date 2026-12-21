"""What an opening count starts from: the last closing count, minus wastage recorded after it, plus
purchases recorded after it (never below 0). Quantities are in each item's base unit, like every
stored quantity. An item the closing count did not count (skipped, or added since) starts from 0 and
still gets the later purchases and wastage."""

from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Sum

from purchases.models import PurchaseLine
from wastage.models import WastageEntry

from .models import CountLineState, CountType, StockCount

ZERO = Decimal("0")
# Typed values go through a display unit (kg, L) and back: allow a thousandth of the base unit.
TOLERANCE = Decimal("0.001")


@dataclass
class OpeningPrefill:
    closing: StockCount
    # item id -> (quantity to start from, wastage since closing, bought since closing)
    rows: dict[int, tuple[Decimal, Decimal, Decimal]]


def opening_prefill(business, item_ids) -> OpeningPrefill | None:
    """None when the business has no closing count yet."""
    closing = (
        StockCount.objects.filter(business=business, count_type=CountType.CLOSING)
        .select_related("counted_by")
        .order_by("-submitted_at", "-id")
        .first()
    )
    if closing is None:
        return None
    ids = list(item_ids)
    counted = {
        row["stock_item_id"]: row["counted_qty"]
        for row in closing.lines.filter(state=CountLineState.COUNTED, counted_qty__isnull=False)
        .filter(stock_item_id__in=ids)
        .values("stock_item_id", "counted_qty")
    }
    wasted = {
        row["stock_item_id"]: row["total"]
        for row in WastageEntry.objects.filter(
            business=business,
            is_deleted=False,
            recorded_at__gt=closing.submitted_at,
            stock_item_id__in=ids,
        )
        .values("stock_item_id")
        .annotate(total=Sum("quantity"))
    }
    bought = {
        row["stock_item_id"]: row["total"]
        for row in PurchaseLine.objects.filter(
            purchase__business=business,
            purchase__is_deleted=False,
            purchase__created_at__gt=closing.submitted_at,
            stock_item_id__in=ids,
        )
        .values("stock_item_id")
        .annotate(total=Sum("quantity"))
    }
    rows = {}
    for item_id in ids:
        waste = wasted.get(item_id) or ZERO
        buy = bought.get(item_id) or ZERO
        quantity = max(ZERO, (counted.get(item_id) or ZERO) - waste + buy)
        rows[item_id] = (quantity, waste, buy)
    return OpeningPrefill(closing=closing, rows=rows)


def matches_prefill(prefill: OpeningPrefill | None, item_id: int, quantity) -> bool:
    """True when a counted quantity is the untouched prefilled value."""
    if prefill is None or quantity is None or item_id not in prefill.rows:
        return False
    return abs(Decimal(quantity) - prefill.rows[item_id][0]) <= TOLERANCE
