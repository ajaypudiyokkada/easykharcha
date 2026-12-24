"""Stock figures for every item of a business, worked out together in a fixed number of queries.

`low_stock.estimated_stock_now`, `estimated_stock_bought_only` and `avg_daily_expected_usage` give
these numbers one item at a time, each firing a handful of queries per stock item and per dish that
uses it. A screen that shows 70 items therefore ran several hundred queries, and Home asks for it
five ways at once (today/, alerts/, low-stock/, stock-items/, reports/summary/).

`figures()` returns the same numbers for all the items in about nine queries, however many items,
dishes or days of sales there are:

    1 last counted line per item      4 recipe lines (dishes)     7 bill sales
    2 purchases since each count      5 base ingredients          8 manual sales (by date)
    3 wastage since each count        6 dishes using each base    9 the 14-day sales totals

The old per-item functions stay for single-item callers and as the reference these numbers are
tested against (stock/test_on_hand_batch.py).

The result is cached per business for a short time under a "stock version". Any change that can move
a stock figure bumps the version (every successful write through the API, see
config/request_logging.py's StockVersionMiddleware, plus the saves wired in stock/signals.py), so the
next read recomputes. The 60 second life is only a backstop for writes made outside the API."""

import uuid
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.db.models import OuterRef, Q, Subquery, Sum
from django.utils import timezone

from counts.models import CountLine, CountLineState
from purchases.models import PurchaseLine
from sales.models import Sale, SaleSource
from wastage.models import WastageEntry

from .models import BaseIngredient, RecipeStatus, SellItemBase, SellItemIngredient, StockItem

ZERO = Decimal("0")
HUNDRED = Decimal("100")
USAGE_WINDOW_DAYS = 14
CACHE_SECONDS = 60

_USED = (RecipeStatus.CONFIRMED, RecipeStatus.UNCONFIRMED)

# Attach-on-hand reads "everything bought since the count counts, even a purchase timed a little
# ahead"; everything else reads up to now. Two cached results per business.
MODE_NOW = "now"
MODE_LATER = "later"


@dataclass
class ItemFigures:
    """What estimated_stock_now / estimated_stock_bought_only / avg_daily_expected_usage give for
    one item. `estimate` is None for an item never counted (estimated_stock_now's own None);
    `bought_only` is only worked out for such items (None when there are no purchases either)."""

    estimate: dict | None
    bought_only: Decimal | None
    avg_daily: Decimal


class Series:
    """Quantities at points in time (or dates), summed over a range by bisecting a running total,
    so slicing one series for every stock item that uses a dish costs a lookup, not a scan."""

    def __init__(self):
        self._rows: list[tuple] = []
        self._keys: list = []
        self._running: list[Decimal] = [ZERO]

    def add(self, key, quantity: Decimal) -> None:
        self._rows.append((key, quantity))

    def finish(self) -> "Series":
        self._rows.sort(key=lambda row: row[0])
        self._keys = [key for key, _ in self._rows]
        for _, quantity in self._rows:
            self._running.append(self._running[-1] + quantity)
        return self

    def between(self, low, high, *, low_open: bool) -> Decimal:
        """Sum for low < key <= high (low_open) or low <= key <= high."""
        if not self._keys:
            return ZERO
        start = bisect_right(self._keys, low) if low_open else bisect_left(self._keys, low)
        end = bisect_right(self._keys, high)
        if end <= start:
            return ZERO
        return self._running[end] - self._running[start]


def _version_key(business_id: int) -> str:
    return f"stockver:{business_id}"


def stock_version(business_id: int) -> str:
    return cache.get(_version_key(business_id)) or "0"


def bump_stock_version(business_id: int) -> None:
    """Called after anything that can change a stock figure: the next read recomputes."""
    cache.set(_version_key(business_id), uuid.uuid4().hex, None)


def recipes_by_stock_item(business, ids: list[int]) -> dict[int, dict[int, list]]:
    """stock item id -> {dish id: [recipe_status, quantity per portion]}, the same sum
    base_expansion.quantity_per_portion_by_sell_item gives: a dish's own line plus, for every base
    containing the item, the base's quantity per dish scaled by the item's share of the batch."""
    out: dict[int, dict[int, list]] = defaultdict(dict)
    direct = SellItemIngredient.objects.filter(
        stock_item_id__in=ids, sell_item__business=business, sell_item__active=True
    ).values_list("stock_item_id", "sell_item_id", "sell_item__recipe_status", "quantity")
    for stock_id, dish_id, status, quantity in direct:
        entry = out[stock_id].setdefault(dish_id, [status, ZERO])
        entry[1] += quantity

    base_rows = list(
        BaseIngredient.objects.filter(stock_item_id__in=ids, base__business=business).values_list(
            "stock_item_id", "base_id", "quantity_per_1000", "base__batch_yield_qty"
        )
    )
    if base_rows:
        base_ids = {base_id for _, base_id, _, _ in base_rows}
        used_in: dict[int, list] = defaultdict(list)
        for base_id, dish_id, status, quantity in SellItemBase.objects.filter(
            base_id__in=base_ids, sell_item__business=business, sell_item__active=True
        ).values_list("base_id", "sell_item_id", "sell_item__recipe_status", "quantity"):
            used_in[base_id].append((dish_id, status, quantity))
        for stock_id, base_id, per_1000, batch_yield in base_rows:
            for dish_id, status, dish_quantity in used_in.get(base_id, []):
                entry = out[stock_id].setdefault(dish_id, [status, ZERO])
                entry[1] += dish_quantity * (per_1000 / batch_yield)
    return out


def compute(business, items, as_of) -> dict[int, ItemFigures]:
    """The figures for `items` (StockItem rows of `business`) as of `as_of`, never cached."""
    ids = [item.id for item in items]
    if not ids:
        return {}
    tz = ZoneInfo(business.timezone)
    today = timezone.localtime(timezone.now(), tz).date()

    # 1. Each item's last counted line, newest count first (estimated_stock_now's own ordering).
    latest = CountLine.objects.filter(
        stock_item=OuterRef("pk"), state=CountLineState.COUNTED
    ).order_by("-count__submitted_at", "-id")
    last_count = {
        row["id"]: (row["c_qty"], row["c_at"])
        for row in StockItem.objects.filter(id__in=ids)
        .annotate(
            c_qty=Subquery(latest.values("counted_qty")[:1]),
            c_at=Subquery(latest.values("count__submitted_at")[:1]),
        )
        .values("id", "c_qty", "c_at")
    }
    counted = {i for i, (qty, at) in last_count.items() if at is not None and qty is not None}
    uncounted = [i for i in ids if i not in counted]
    since_by_item = {i: last_count[i][1] for i in counted}
    earliest_count = min(since_by_item.values()) if since_by_item else None

    # 2/3. Purchases and wastage: everything for an uncounted item (its first purchase is the start),
    # only what is newer than the oldest count for the rest.
    def newer_or_uncounted(field: str) -> Q:
        cond = Q(stock_item_id__in=uncounted)
        if earliest_count is not None:
            cond |= Q(**{f"{field}__gt": earliest_count})
        return cond

    bought_rows: dict[int, list] = defaultdict(list)
    for stock_id, quantity, at in (
        PurchaseLine.objects.filter(
            stock_item_id__in=ids,
            purchase__is_deleted=False,
            purchase__purchase_date_time__lte=as_of,
        )
        .filter(newer_or_uncounted("purchase__purchase_date_time"))
        .values_list("stock_item_id", "quantity", "purchase__purchase_date_time")
    ):
        bought_rows[stock_id].append((at, quantity))
    wasted_rows: dict[int, list] = defaultdict(list)
    for stock_id, quantity, at in (
        WastageEntry.objects.filter(stock_item_id__in=ids, is_deleted=False, recorded_at__lte=as_of)
        .filter(newer_or_uncounted("recorded_at"))
        .values_list("stock_item_id", "quantity", "recorded_at")
    ):
        wasted_rows[stock_id].append((at, quantity))

    # 4-6. Which dishes use each item, and how much per portion.
    recipes = recipes_by_stock_item(business, ids)
    dish_ids = {
        dish_id
        for per_item in recipes.values()
        for dish_id, (status, _) in per_item.items()
        if status in _USED
    }

    # 7-9. Sales of those dishes: bill sales by when they were made, manual ones by their date,
    # and the last 14 days' totals for the average.
    bills: dict[int, Series] = defaultdict(Series)
    manual: dict[int, Series] = defaultdict(Series)
    recent: dict[int, Decimal] = {}
    starts = list(since_by_item.values()) + [
        min(at for at, _ in bought_rows[i]) for i in uncounted if bought_rows.get(i)
    ]
    window_floor = min(starts) if starts else None
    if dish_ids:
        base = Sale.objects.filter(business=business, sell_item_id__in=dish_ids, is_deleted=False)
        if window_floor is not None:
            for dish_id, at, quantity in (
                base.exclude(source=SaleSource.MANUAL)
                .filter(created_at__gt=window_floor, created_at__lte=as_of)
                .values_list("sell_item_id", "created_at", "quantity")
            ):
                bills[dish_id].add(at, quantity)
            for dish_id, day, total in (
                base.filter(
                    source=SaleSource.MANUAL,
                    business_date__gte=timezone.localtime(window_floor, tz).date(),
                    business_date__lte=timezone.localtime(as_of, tz).date(),
                )
                .values_list("sell_item_id", "business_date")
                .annotate(total=Sum("quantity"))
            ):
                manual[dish_id].add(day, total)
        recent_start = today - timedelta(days=USAGE_WINDOW_DAYS - 1)
        recent = dict(
            base.filter(business_date__gte=recent_start, business_date__lte=today)
            .values_list("sell_item_id")
            .annotate(total=Sum("quantity"))
        )
        for series in (*bills.values(), *manual.values()):
            series.finish()

    def expected(stock_id: int, since) -> tuple[Decimal, Decimal]:
        """(confirmed, unconfirmed) usage between `since` and as_of, split as units_sold does."""
        start_day = timezone.localtime(since, tz).date()
        end_day = timezone.localtime(as_of, tz).date()
        confirmed = unconfirmed = ZERO
        for dish_id, (status, per_portion) in recipes.get(stock_id, {}).items():
            if status not in _USED:
                continue
            sold = ZERO
            if dish_id in manual:
                sold += manual[dish_id].between(start_day, end_day, low_open=False)
            if dish_id in bills:
                sold += bills[dish_id].between(since, as_of, low_open=True)
            if status == RecipeStatus.CONFIRMED:
                confirmed += sold * per_portion
            else:
                unconfirmed += sold * per_portion
        return confirmed, unconfirmed

    results: dict[int, ItemFigures] = {}
    for stock_id in ids:
        avg = ZERO
        for dish_id, (status, per_portion) in recipes.get(stock_id, {}).items():
            if status == RecipeStatus.CONFIRMED:
                avg += recent.get(dish_id, ZERO) * per_portion
        avg_daily = avg / Decimal(USAGE_WINDOW_DAYS)

        estimate = None
        bought_only = None
        if stock_id in counted:
            counted_qty, since = last_count[stock_id]
            purchased = sum(
                (q for at, q in bought_rows.get(stock_id, []) if since < at <= as_of), ZERO
            )
            wasted = sum(
                (q for at, q in wasted_rows.get(stock_id, []) if since < at <= as_of), ZERO
            )
            confirmed, unconfirmed = expected(stock_id, since)
            denominator = confirmed + unconfirmed
            coverage = (confirmed / denominator) * HUNDRED if denominator > ZERO else None
            estimate = {
                "estimate": counted_qty + purchased - wasted - confirmed - unconfirmed,
                "is_estimate": True,
                "coverage_pct": coverage,
                "last_counted_at": since,
                "partly_unconfirmed": unconfirmed > ZERO,
            }
        else:
            rows = bought_rows.get(stock_id, [])
            if rows:
                first_at = min(at for at, _ in rows)
                bought = sum((q for _, q in rows), ZERO)
                wasted = sum((q for at, q in wasted_rows.get(stock_id, []) if first_at < at), ZERO)
                confirmed, unconfirmed = expected(stock_id, first_at)
                bought_only = max(ZERO, bought - wasted - confirmed - unconfirmed)
        results[stock_id] = ItemFigures(estimate, bought_only, avg_daily)
    return results


def figures(business, items=None, *, mode: str = MODE_NOW) -> dict[int, ItemFigures]:
    """Figures for `items` (default: every active item), from the cache when a fresh result for
    this stock version exists. Items the cached result does not cover (turned-off ones, a brand new
    item) are worked out on the spot and not cached."""
    as_of = timezone.now() + (timedelta(days=1) if mode == MODE_LATER else timedelta())
    key = f"stockfig:{business.id}:{stock_version(business.id)}:{mode}"
    cached = cache.get(key)
    if cached is None:
        active = list(business.stock_items.filter(active=True))
        cached = compute(business, active, as_of)
        cache.set(key, cached, CACHE_SECONDS)
    if items is None:
        return cached
    missing = [item for item in items if item.id not in cached]
    if not missing:
        return cached
    return {**cached, **compute(business, missing, as_of)}
