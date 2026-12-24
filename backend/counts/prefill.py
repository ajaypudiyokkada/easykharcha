"""What a count form starts from. Staff don't count from scratch: each count starts from the previous
physical count, and only wastage adjusts it.

  - Opening: the last closing count.
  - Closing: today's opening count (or, when today's opening was skipped, the last closing count).
  - Per item: that count's value, minus the wastage recorded after it (WastageEntry.recorded_at),
    never below 0. No purchases and no sales: expected stock lives on the owner's side (on hand, low
    stock, the gap), never in the count form.
  - An item that count skipped falls back to its own most recent counted line from any count (opening,
    closing or an import), minus the wastage since that count. An item never counted has no value
    (blank), not 0.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from wastage.models import WastageEntry

from .models import CountLine, CountLineState, CountType, StockCount

ZERO = Decimal("0")
# Typed values go through a display unit (kg, L) and back: allow a thousandth of the base unit.
TOLERANCE = Decimal("0.001")


@dataclass
class PrefillRow:
    quantity: Decimal | None  # None: never counted, so the row starts blank
    wastage: Decimal = ZERO  # taken off since the source count
    source: dict | None = None  # {count_id, count_type, submitted_at, counted_by_name}


@dataclass
class CountPrefill:
    # The count the form is based on (None when there is none and every row falls back per item).
    source: StockCount | None
    rows: dict[int, PrefillRow] = field(default_factory=dict)


def _source_info(count: StockCount) -> dict:
    return {
        "count_id": count.id,
        "count_type": count.count_type,
        "submitted_at": count.submitted_at.isoformat(),
        "counted_by_name": count.counted_by.name if count.counted_by else "",
    }


def base_count(business, count_type: str, business_date) -> StockCount | None:
    """The count a new `count_type` count starts from."""
    counts = StockCount.objects.filter(business=business).select_related("counted_by")
    if count_type == CountType.CLOSING:
        todays_opening = counts.filter(
            count_type=CountType.OPENING, business_date=business_date
        ).first()
        if todays_opening is not None:
            return todays_opening
    return counts.filter(count_type=CountType.CLOSING).order_by("-submitted_at", "-id").first()


def count_prefill(business, count_type: str, business_date, item_ids) -> CountPrefill | None:
    """None when nothing has ever been counted (every row blank)."""
    ids = list(item_ids)
    source = base_count(business, count_type, business_date)

    in_source: dict[int, Decimal] = {}
    if source is not None:
        in_source = dict(
            source.lines.filter(
                state=CountLineState.COUNTED, counted_qty__isnull=False, stock_item_id__in=ids
            ).values_list("stock_item_id", "counted_qty")
        )

    # Items the source count skipped: their own most recent counted line from any count.
    fallback: dict[int, tuple[Decimal, StockCount]] = {}
    missing = [i for i in ids if i not in in_source]
    if missing:
        lines = (
            CountLine.objects.filter(
                count__business=business,
                stock_item_id__in=missing,
                state=CountLineState.COUNTED,
                counted_qty__isnull=False,
            )
            # A spot check never becomes the starting point of an opening or closing form.
            .exclude(count__count_type=CountType.SPOT)
            .select_related("count", "count__counted_by")
            .order_by("stock_item_id", "-count__submitted_at", "-id")
        )
        for line in lines:
            fallback.setdefault(line.stock_item_id, (line.counted_qty, line.count))

    if not in_source and not fallback:
        return None

    # Each row's wastage is cut at its own source count's time.
    since_by_item: dict[int, tuple[Decimal, StockCount]] = {}
    for item_id in ids:
        if item_id in in_source and source is not None:
            since_by_item[item_id] = (in_source[item_id], source)
        elif item_id in fallback:
            since_by_item[item_id] = fallback[item_id]
    oldest = min(count.submitted_at for _, count in since_by_item.values())
    wasted: dict[int, Decimal] = {}
    for item_id, quantity, at in WastageEntry.objects.filter(
        business=business,
        is_deleted=False,
        stock_item_id__in=list(since_by_item),
        recorded_at__gt=oldest,
    ).values_list("stock_item_id", "quantity", "recorded_at"):
        if at > since_by_item[item_id][1].submitted_at:
            wasted[item_id] = wasted.get(item_id, ZERO) + quantity

    rows: dict[int, PrefillRow] = {}
    for item_id in ids:
        if item_id not in since_by_item:
            rows[item_id] = PrefillRow(quantity=None)
            continue
        counted, count = since_by_item[item_id]
        waste = wasted.get(item_id, ZERO)
        rows[item_id] = PrefillRow(
            quantity=max(ZERO, counted - waste), wastage=waste, source=_source_info(count)
        )
    return CountPrefill(source=source, rows=rows)


def matches_prefill(prefill: CountPrefill | None, item_id: int, quantity) -> bool:
    """True when a counted quantity is the untouched pre-filled value (False when there is no prefill
    or the item has no starting value)."""
    if prefill is None or quantity is None:
        return False
    row = prefill.rows.get(item_id)
    if row is None or row.quantity is None:
        return False
    return abs(Decimal(quantity) - row.quantity) <= TOLERANCE
