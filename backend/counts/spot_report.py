"""C4 report: each spot-checked item, what was counted, what it was expected to be just before that
(same expected-stock maths as on hand), the difference, who and when. Big differences are flagged."""

from decimal import Decimal

from stock.low_stock import estimated_stock_now
from stock.units import display_quantities

from .models import CountLineState, CountType, StockCount

ZERO = Decimal("0")
BIG_SHARE = Decimal("0.10")  # more than 10% of what was expected
MIN_BIG = Decimal("1")


def spot_rows(business, start, end, limit: int = 60) -> list[dict]:
    counts = (
        StockCount.objects.filter(
            business=business,
            count_type=CountType.SPOT,
            submitted_at__gte=start,
            submitted_at__lt=end,
        )
        .select_related("counted_by")
        .prefetch_related("lines__stock_item")
        .order_by("-submitted_at")
    )
    rows = []
    for count in counts:
        for line in count.lines.all():
            if line.state != CountLineState.COUNTED or line.counted_qty is None:
                continue
            item = line.stock_item
            info = estimated_stock_now(
                business, item, as_of=count.submitted_at, before_count_id=count.id
            )
            expected = max(ZERO, info["estimate"]) if info else None
            difference = line.counted_qty - expected if expected is not None else None
            big = difference is not None and abs(difference) > max(
                abs(expected) * BIG_SHARE, MIN_BIG
            )
            shown, unit = display_quantities(
                {
                    "counted": line.counted_qty,
                    "expected": expected if expected is not None else ZERO,
                    "difference": difference if difference is not None else ZERO,
                },
                item.unit,
            )
            rows.append(
                {
                    "count_id": count.id,
                    "stock_item": item.id,
                    "name": item.name,
                    "unit": unit,
                    "counted": str(shown["counted"]),
                    "expected": str(shown["expected"]) if expected is not None else None,
                    "difference": str(shown["difference"]) if difference is not None else None,
                    "big": bool(big),
                    "by": count.counted_by.name if count.counted_by else "",
                    "at": count.submitted_at.isoformat(),
                }
            )
            if len(rows) >= limit:
                return rows
    return rows
