"""Units of a dish sold in a window, for expected-usage maths (stock on hand, low stock, the count gap).

Two kinds of sale are timed differently:
  - manual sales (someone typed a day's totals in): by their `business_date`, as always, so a sale for
    yesterday entered today still counts on yesterday.
  - bill sales (an invoice or an order): by when they were really made (`created_at`), after the
    previous count and up to the next one. A bill rung up at 10:30 before an 11:00 opening count is
    already in that count: it is never subtracted again after it.
"""

from decimal import Decimal

from django.db.models import Sum

from .models import Sale, SaleSource

ZERO = Decimal("0")


def units_sold(
    business, sell_item, window_start, window_end, since_dt=None, until_dt=None
) -> Decimal:
    """Without `since_dt`/`until_dt`, every sale is placed by its business_date (the old rule, still
    used for averages)."""
    base = Sale.objects.filter(business=business, sell_item=sell_item, is_deleted=False)

    def total(qs) -> Decimal:
        return qs.aggregate(total=Sum("quantity"))["total"] or ZERO

    by_date = base.filter(business_date__gte=window_start, business_date__lte=window_end)
    if since_dt is None or until_dt is None:
        return total(by_date)
    return total(by_date.filter(source=SaleSource.MANUAL)) + total(
        base.exclude(source=SaleSource.MANUAL).filter(
            created_at__gt=since_dt, created_at__lte=until_dt
        )
    )
