"""Step 14's stock-gap math, pulled out of views.py so Step 15's alerts app can reuse the exact
same computation for the gap_flagged alert type instead of a second implementation."""

from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from django.db.models import OuterRef, Subquery, Sum
from django.utils import timezone

from businesses.models import Business
from purchases.models import PurchaseLine
from sales.models import Sale, SaleSource
from sales.usage import units_sold
from stock.base_expansion import quantity_per_portion_by_sell_item
from stock.models import RecipeStatus, SellItem, StockItem
from stock.on_hand_batch import Series, recipes_by_stock_item
from stock.units import display_quantities
from wastage.models import WastageEntry

from .business_day import business_date_for
from .models import CountLine, CountLineState, CountType, StockCount

ZERO = Decimal("0")
HUNDRED = Decimal("100")
# U2b1b1 (docs/BASES_PLAN.md secs 1-2): below this, the recipe picture is too thin to trust at
# all — same "not compared" shape the old all-or-nothing not_confirmed check used.
COVERAGE_NOT_COMPARABLE_PCT = Decimal("40")
# At/above this, a line is "real" (alert-eligible, tolerance widened by how far under 100% it
# is); between the two it's shown but never alerted on.
COVERAGE_REAL_GAP_PCT = Decimal("70")


def unit_cost_for(stock_item) -> Decimal | None:
    """The item's last purchase price, falling back to its usual price, else None — same rule
    wastage/views.py uses for unit_cost_at_entry, duplicated here rather than imported since that
    one is captured once at entry time and this one is computed fresh on every read."""
    last_line = (
        PurchaseLine.objects.filter(stock_item=stock_item, purchase__is_deleted=False)
        .order_by("-purchase__purchase_date_time", "-id")
        .first()
    )
    if last_line is not None:
        return last_line.unit_price
    return stock_item.usual_price


def unit_costs_for(stock_items) -> dict[int, Decimal | None]:
    """unit_cost_for for many items in one query: each item's last purchase price, else its usual
    price, else None."""
    items = list(stock_items)
    latest = PurchaseLine.objects.filter(
        stock_item=OuterRef("pk"), purchase__is_deleted=False
    ).order_by("-purchase__purchase_date_time", "-id")
    last_price = dict(
        StockItem.objects.filter(id__in=[i.id for i in items])
        .annotate(last_price=Subquery(latest.values("unit_price")[:1]))
        .values_list("id", "last_price")
    )
    return {
        item.id: (last_price[item.id] if last_price.get(item.id) is not None else item.usual_price)
        for item in items
    }


def _local_date(business: Business, at):
    """The plain business-timezone calendar date `at` falls on — the same unshifted notion of
    "date" a Sale's own business_date is recorded under (sales/views.py's `_business_today`),
    unlike StockCount.business_date, which is shifted by day_starts_hour."""
    return timezone.localtime(at, ZoneInfo(business.timezone)).date()


def gap_window(
    business: Business, prev_count: StockCount, count: StockCount
) -> tuple[object, object]:
    """The date range sales are compared over — from the previous count (its own date, or the day
    after, depending on whether it was an opening or closing count) to this count (its own date, or
    the day before). Built from each count's submitted_at, not its (possibly day_starts_hour-
    shifted) business_date: a Sale's own business_date is always the plain calendar date it was
    recorded under, so matching against the counts' plain calendar dates is what keeps a late-night
    count (e.g. a closing at 01:00, business_date the previous day) lined up with same-night sales
    recorded under the next calendar date — otherwise that night's sales fall outside the window and
    expected_used comes out short. Can end up inverted (e.g. a closing count immediately followed by
    next morning's opening count) — that's a legitimately empty window, not an error; the caller's
    date range ends up empty too."""
    prev_date = _local_date(business, prev_count.submitted_at)
    count_date = _local_date(business, count.submitted_at)
    window_start = (
        prev_date if prev_count.count_type == CountType.OPENING else prev_date + timedelta(days=1)
    )
    window_end = (
        count_date if count.count_type == CountType.CLOSING else count_date - timedelta(days=1)
    )
    return window_start, window_end


def sale_business_days(business: Business, start, end) -> set:
    """The business days in [start, end] that have at least one sale. A manual entry counts on the day
    it was typed for. A bill (an invoice or an order) counts on the business day it was made in: one
    rung up at 01:50 belongs to the day before, however its calendar date reads."""
    tz = ZoneInfo(business.timezone)
    hour = business.settings.day_starts_hour
    begins = datetime.combine(start, time(hour=hour), tzinfo=tz)
    ends = datetime.combine(end + timedelta(days=1), time(hour=hour), tzinfo=tz)
    live = Sale.objects.filter(business=business, is_deleted=False)
    days = set(
        live.filter(source=SaleSource.MANUAL, business_date__gte=start, business_date__lte=end)
        .values_list("business_date", flat=True)
        .distinct()
    )
    for made_at in (
        live.exclude(source=SaleSource.MANUAL)
        .filter(created_at__gte=begins, created_at__lt=ends)
        .values_list("created_at", flat=True)
    ):
        days.add(business_date_for(business, made_at))
    return days


def missing_check_days(business: Business, prev_count, count: StockCount) -> tuple[object, object]:
    """The first and last BUSINESS day (shifted by day_starts_hour) that must have a sale for a gap to
    be comparable. Same start/end rule as gap_window (an opening count's own day, a closing count's own
    day), only the days are business days."""
    prev_day = business_date_for(business, prev_count.submitted_at)
    count_day = business_date_for(business, count.submitted_at)
    start = prev_day if prev_count.count_type == CountType.OPENING else prev_day + timedelta(days=1)
    end = count_day if count.count_type == CountType.CLOSING else count_day - timedelta(days=1)
    return start, end


def gap_for_line(
    business: Business,
    stock_item,
    used_since_last_count: Decimal | None,
    prev_count: StockCount | None,
    count: StockCount,
    gap_alert_pct: Decimal,
    data: "GapBatch | None" = None,
) -> dict:
    """Step 14: expected_used/gap_qty/gap_value/gap_status/gap_reason for one count line. `data`, when
    given (lines_with_gap does), supplies the recipe, sales and price lookups from queries already run
    for every line at once; without it each lookup queries the database itself, as before. Owner and
    Manager only — gated upstream by CountDetailView's own counts.review check, since Head chef and
    Helper have no permission to reach this endpoint at all."""
    empty = {
        "expected_used": None,
        "gap_qty": None,
        "gap_value": None,
        "gap_status": "not_comparable",
        "gap_reason": None,
        "flagged": False,
        "coverage_pct": None,
        "gap_tolerance_pct": None,
    }
    if stock_item.is_consumable:
        # Salt, spices, oil and the like are not in recipes, so there is nothing to compare with.
        return {**empty, "gap_reason": {"code": "consumable"}}
    if prev_count is None or used_since_last_count is None:
        return {**empty, "gap_reason": {"code": "no_previous_count"}}

    # U2b1b2 (docs/BASES_PLAN.md secs 1-2, 8.2): per sell item, how much of this stock item one
    # portion uses — already folding in both a dish's own direct ingredient line and, one level
    # down, every base it uses that contains this stock item. The rest of this function (sales
    # lookup, confirmed/unconfirmed split, expected_used sum) doesn't care which path it came from.
    if data is not None:
        quantity_by_sell_item = data.recipe(stock_item)
    else:
        quantity_by_sell_item = quantity_per_portion_by_sell_item(business, stock_item)
    if not quantity_by_sell_item:
        return {**empty, "gap_reason": {"code": "not_sold"}}

    # U2b1b1 (docs/BASES_PLAN.md secs 1-2): a dish whose recipe isn't confirmed (a future AI
    # estimate still awaiting review) no longer blocks this stock item outright — its expected
    # usage counts toward the coverage split below instead, same "at least one real line" spirit
    # as before but graduated instead of all-or-nothing. A NONE-status dish never reaches here at
    # all: it has no ingredient/base rows by construction (RecipeStatus's own docstring), so it
    # never contributes to either sum.
    confirmed_items = {
        sell_item: qty
        for sell_item, qty in quantity_by_sell_item.items()
        if sell_item.recipe_status == RecipeStatus.CONFIRMED
    }
    unconfirmed_items = {
        sell_item: qty
        for sell_item, qty in quantity_by_sell_item.items()
        if sell_item.recipe_status == RecipeStatus.UNCONFIRMED
    }

    window_start, window_end = gap_window(business, prev_count, count)
    # "Sales missing" asks whether every BUSINESS day in the window has a sale. A count saved at 00:30
    # belongs to the business day before (day_starts_hour), and only that day needs sales; the new
    # calendar date has none yet. (The window above stays on calendar dates: that is how sales are
    # dated and counted.)
    check_start, check_end = missing_check_days(business, prev_count, count)
    window_dates = []
    if check_end >= check_start:
        window_dates = [
            check_start + timedelta(days=i) for i in range((check_end - check_start).days + 1)
        ]

    if window_dates:
        if data is not None:
            sale_dates = data.sale_dates
        else:
            sale_dates = sale_business_days(business, check_start, check_end)
        missing_dates = [d for d in window_dates if d not in sale_dates]
        if missing_dates:
            return {
                **empty,
                "gap_reason": {
                    "code": "sales_missing",
                    "dates": [d.isoformat() for d in missing_dates],
                },
            }

    def _expected(items: dict) -> Decimal:
        total = ZERO
        for sell_item, qty_per_portion in items.items():
            if data is not None:
                sold = data.units_sold(
                    sell_item, window_start, window_end, prev_count.submitted_at, count.submitted_at
                )
            else:
                sold = units_sold(
                    business,
                    sell_item,
                    window_start,
                    window_end,
                    prev_count.submitted_at,
                    count.submitted_at,
                )
            total += sold * qty_per_portion
        return total

    confirmed_expected = _expected(confirmed_items)
    unconfirmed_expected = _expected(unconfirmed_items)
    denominator = confirmed_expected + unconfirmed_expected
    if denominator == ZERO:
        return {**empty, "gap_reason": {"code": "low_recipe_coverage", "coverage_pct": None}}

    coverage_pct = (confirmed_expected / denominator) * HUNDRED
    if coverage_pct < COVERAGE_NOT_COMPARABLE_PCT:
        return {
            **empty,
            "gap_reason": {"code": "low_recipe_coverage", "coverage_pct": coverage_pct},
        }

    # Below COVERAGE_REAL_GAP_PCT the figure is shown (indicative) but never alerted on, so the
    # gap/tolerance numbers are still computed against confirmed_expected only — unconfirmed
    # recipes only ever widen the coverage denominator, never the expected-usage target itself.
    expected_used = confirmed_expected
    gap_qty = used_since_last_count - expected_used
    unit_cost = data.unit_cost(stock_item) if data is not None else unit_cost_for(stock_item)
    gap_value = gap_qty * unit_cost if unit_cost is not None else None

    if coverage_pct >= COVERAGE_REAL_GAP_PCT:
        gap_tolerance_pct = gap_alert_pct * (HUNDRED / coverage_pct)
        threshold = (gap_tolerance_pct / HUNDRED) * expected_used
        return {
            "expected_used": expected_used,
            "gap_qty": gap_qty,
            "gap_value": gap_value,
            "gap_status": "ok",
            "gap_reason": None,
            "flagged": abs(gap_qty) > threshold,
            "coverage_pct": coverage_pct,
            "gap_tolerance_pct": gap_tolerance_pct,
        }

    return {
        "expected_used": expected_used,
        "gap_qty": gap_qty,
        "gap_value": gap_value,
        "gap_status": "indicative",
        "gap_reason": None,
        "flagged": False,
        "coverage_pct": coverage_pct,
        "gap_tolerance_pct": None,
    }


class GapBatch:
    """Everything lines_with_gap needs for every line of one count, fetched together: each item's
    previous counted line, the purchases and wastage in between, its recipe lines, the sales of those
    dishes and the unit prices. The queries are fixed in number, however many lines the count has.
    The gap maths itself is still gap_for_line's, unchanged; this only answers its lookups."""

    def __init__(self, business: Business, count: StockCount, lines: list):
        self.business = business
        self.count = count
        ids = [line.stock_item_id for line in lines]
        self.stock_items = [line.stock_item for line in lines]

        # Each item's latest earlier counted line (the same ordering lines_with_gap always used).
        prev = (
            CountLine.objects.filter(
                stock_item=OuterRef("pk"),
                count__business=business,
                state=CountLineState.COUNTED,
                count__submitted_at__lt=count.submitted_at,
            )
            .exclude(count=count)
            .exclude(count__count_type=CountType.SPOT)  # a spot check is never "the previous count"
            .order_by("-count__submitted_at")
        )
        self.prev: dict[int, tuple] = {}
        for row in (
            ()
            if count.count_type == CountType.SPOT
            else (
                StockItem.objects.filter(id__in=ids)
                .annotate(
                    p_qty=Subquery(prev.values("counted_qty")[:1]),
                    p_at=Subquery(prev.values("count__submitted_at")[:1]),
                    p_type=Subquery(prev.values("count__count_type")[:1]),
                )
                .values("id", "p_qty", "p_at", "p_type")
            )
        ):
            if row["p_at"] is not None:
                self.prev[row["id"]] = (row["p_qty"], row["p_at"], row["p_type"])

        # Purchases and wastage between each item's previous count and this one.
        self.bought: dict[int, list] = defaultdict(list)
        self.wasted: dict[int, list] = defaultdict(list)
        if self.prev:
            earliest = min(at for _, at, _ in self.prev.values())
            for stock_id, quantity, at in PurchaseLine.objects.filter(
                stock_item_id__in=list(self.prev),
                purchase__business=business,
                purchase__is_deleted=False,
                purchase__purchase_date_time__gt=earliest,
                purchase__purchase_date_time__lte=count.submitted_at,
            ).values_list("stock_item_id", "quantity", "purchase__purchase_date_time"):
                self.bought[stock_id].append((at, quantity))
            for stock_id, quantity, at in WastageEntry.objects.filter(
                stock_item_id__in=list(self.prev),
                business=business,
                is_deleted=False,
                recorded_at__gt=earliest,
                recorded_at__lte=count.submitted_at,
            ).values_list("stock_item_id", "quantity", "recorded_at"):
                self.wasted[stock_id].append((at, quantity))

        # Recipes, the dishes themselves, and their sales over the whole span of the count.
        self._recipes = recipes_by_stock_item(business, ids)
        dish_ids = {d for per_item in self._recipes.values() for d in per_item}
        self._dishes = {d.id: d for d in SellItem.objects.filter(id__in=dish_ids)}
        self._bills: dict[int, Series] = defaultdict(Series)
        self._manual: dict[int, Series] = defaultdict(Series)
        self.sale_dates: set = set()
        if self.prev:
            # Sales are dated by calendar day; the days that must have one are business days, which
            # can start a day earlier than the calendar date of the previous count.
            start = business_date_for(business, min(at for _, at, _ in self.prev.values()))
            end = _local_date(business, count.submitted_at)
            sales = Sale.objects.filter(business=business, is_deleted=False)
            self.sale_dates = sale_business_days(business, start, end)
            if dish_ids:
                earliest = min(at for _, at, _ in self.prev.values())
                dish_sales = sales.filter(sell_item_id__in=dish_ids)
                for dish_id, at, quantity in (
                    dish_sales.exclude(source=SaleSource.MANUAL)
                    .filter(created_at__gt=earliest, created_at__lte=count.submitted_at)
                    .values_list("sell_item_id", "created_at", "quantity")
                ):
                    self._bills[dish_id].add(at, quantity)
                for dish_id, day, total in (
                    dish_sales.filter(
                        source=SaleSource.MANUAL, business_date__gte=start, business_date__lte=end
                    )
                    .values_list("sell_item_id", "business_date")
                    .annotate(total=Sum("quantity"))
                ):
                    self._manual[dish_id].add(day, total)
                for series in (*self._bills.values(), *self._manual.values()):
                    series.finish()
        self._costs = unit_costs_for(self.stock_items)

    def between(self, rows: list, low, high) -> Decimal:
        return sum((q for at, q in rows if low < at <= high), ZERO)

    def recipe(self, stock_item) -> dict:
        """The same {dish: quantity per portion} quantity_per_portion_by_sell_item gives."""
        return {
            self._dishes[dish_id]: entry[1]
            for dish_id, entry in self._recipes.get(stock_item.id, {}).items()
            if dish_id in self._dishes
        }

    def units_sold(self, sell_item, window_start, window_end, since, until) -> Decimal:
        total = ZERO
        manual = self._manual.get(sell_item.id)
        if manual is not None:
            total += manual.between(window_start, window_end, low_open=False)
        bills = self._bills.get(sell_item.id)
        if bills is not None:
            total += bills.between(since, until, low_open=True)
        return total

    def unit_cost(self, stock_item):
        return self._costs.get(stock_item.id)


def lines_with_gap(business: Business, count: StockCount, *, batched: bool = True) -> list[dict]:
    """Every line of `count` with its used-since-last-count and (Step 14) stock-gap fields — shared
    by CountDetailView/CountListCreateView (the full lines) and (Step 15) the alerts app's
    gap_flagged alert, so none of them ever compute this differently. `batched=False` is the
    original one-line-at-a-time lookup, kept as the reference the batched numbers are tested
    against."""
    lines = list(count.lines.select_related("stock_item").all())
    gap_alert_pct = business.settings.gap_alert_pct
    data = GapBatch(business, count, lines) if batched else None

    result_lines = []
    for line in lines:
        if data is not None:
            prev = data.prev.get(line.stock_item_id)
            prev_line = None
            if prev is not None:
                prev_line = SimpleNamespace(
                    counted_qty=prev[0],
                    count=SimpleNamespace(submitted_at=prev[1], count_type=prev[2]),
                )
        else:
            prev_line = (
                None
                if count.count_type == CountType.SPOT
                else CountLine.objects.filter(
                    stock_item=line.stock_item,
                    count__business=business,
                    state=CountLineState.COUNTED,
                    count__submitted_at__lt=count.submitted_at,
                )
                .exclude(count=count)
                .exclude(count__count_type=CountType.SPOT)
                .select_related("count")
                .order_by("-count__submitted_at")
                .first()
            )
        previous_qty = prev_line.counted_qty if prev_line else None
        bought = wasted = None
        used_since_last_count = None
        if prev_line is not None and line.counted_qty is not None:
            window_start = prev_line.count.submitted_at
            window_end = count.submitted_at
            if data is not None:
                bought = data.between(
                    data.bought.get(line.stock_item_id, []), window_start, window_end
                )
                wasted = data.between(
                    data.wasted.get(line.stock_item_id, []), window_start, window_end
                )
            else:
                bought = (
                    PurchaseLine.objects.filter(
                        stock_item=line.stock_item,
                        purchase__business=business,
                        purchase__is_deleted=False,
                        purchase__purchase_date_time__gt=window_start,
                        purchase__purchase_date_time__lte=window_end,
                    ).aggregate(total=Sum("quantity"))["total"]
                    or ZERO
                )
                wasted = (
                    WastageEntry.objects.filter(
                        stock_item=line.stock_item,
                        business=business,
                        is_deleted=False,
                        recorded_at__gt=window_start,
                        recorded_at__lte=window_end,
                    ).aggregate(total=Sum("quantity"))["total"]
                    or ZERO
                )
            used_since_last_count = previous_qty + bought - wasted - line.counted_qty

        gap = gap_for_line(
            business,
            line.stock_item,
            used_since_last_count,
            prev_line.count if prev_line else None,
            count,
            gap_alert_pct,
            data,
        )

        # U1b-3b-3: every quantity on this line rolled up onto one shared display unit (the
        # biggest of them decides kg/L vs g/ml, same rule display_quantities uses for the
        # wastage/gap alerts above) — base values are kept alongside, untouched, for anything
        # still doing its own maths against them.
        display, display_unit = display_quantities(
            {
                "counted_qty": line.counted_qty,
                "previous_counted_qty": previous_qty,
                "quantity_bought_since": bought,
                "quantity_wasted_since": wasted,
                "used_since_last_count": used_since_last_count,
                "expected_used": gap["expected_used"],
                "gap_qty": gap["gap_qty"],
            },
            line.stock_item.unit,
        )

        result_lines.append(
            {
                "id": line.id,
                "stock_item": line.stock_item_id,
                "stock_item_name": line.stock_item.name,
                "unit": line.stock_item.unit,
                "state": line.state,
                "counted_qty": line.counted_qty,
                "confirmed_unusual": line.confirmed_unusual,
                "previous_counted_qty": previous_qty,
                "quantity_bought_since": bought,
                "quantity_wasted_since": wasted,
                "used_since_last_count": used_since_last_count,
                # A row left at its pre-filled value was not recounted; when sales say the item was
                # used but the number did not move, the count is probably not a real count of it.
                "not_recounted": line.prefilled,
                "used_but_unchanged": bool(
                    gap["expected_used"]
                    and gap["expected_used"] > ZERO
                    and (
                        line.prefilled
                        or (prev_line is not None and line.counted_qty == previous_qty)
                    )
                ),
                **gap,
                "display_unit": display_unit,
                "display_counted_qty": display["counted_qty"],
                "display_previous_counted_qty": display["previous_counted_qty"],
                "display_quantity_bought_since": display["quantity_bought_since"],
                "display_quantity_wasted_since": display["quantity_wasted_since"],
                "display_used_since_last_count": display["used_since_last_count"],
                "display_expected_used": display["expected_used"],
                "display_gap_qty": display["gap_qty"],
            }
        )
    return result_lines
