"""C3 "only what moved": for each item on a count form, what has happened to it since the count the
form starts from: plates of the dishes that use it sold, purchases, wastage. An item with none of those
is "same as before": the count form keeps its carried-forward value. Shown to counters as a reason under
the name ("Sold 14 plates", "Sold 6 · bought 2 packs", "Wasted 0.5 L"), never as an expected stock."""

from collections import defaultdict
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db.models import Sum
from django.utils import timezone

from purchases.models import PurchaseLine
from sales.models import Sale, SaleSource
from stock.models import RecipeStatus
from stock.on_hand_batch import Series, recipes_by_stock_item
from stock.units import display_quantity
from wastage.models import WastageEntry

ZERO = Decimal("0")
_USED = (RecipeStatus.CONFIRMED, RecipeStatus.UNCONFIRMED)


def _trim(value: Decimal) -> str:
    text = format(value.quantize(Decimal("0.01")).normalize(), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


_PLURALS = {
    "piece": "pieces", "can": "cans", "bottle": "bottles", "packet": "packets", "box": "boxes",
    "pack": "packs", "tray": "trays", "bag": "bags", "roll": "rolls", "sheet": "sheets", "set": "sets",
}  # fmt: skip


def _amount(item, base_qty: Decimal) -> str:
    value, unit = display_quantity(base_qty, item["unit"])
    shown = Decimal(str(value))
    return f"{_trim(shown)} {unit if shown == 1 else _PLURALS.get(unit, unit)}"


def _bought(item, base_qty: Decimal) -> str:
    pack = item["pack_size_base_qty"]
    if pack and pack > 0 and base_qty >= pack:
        packs = base_qty / pack
        word = item["pack_name"] or "pack"
        return f"{_trim(packs)} {word}{'' if packs == 1 else 's'}"
    return _amount(item, base_qty)


def moved_since(business, items: list[dict], since_by_item: dict) -> dict[int, dict | None]:
    """item id -> {"sold_plates", "bought", "wasted", "reason"} for an item that moved since its own
    source time, or None for one that did not. An item with no source time (never counted) is
    {"reason": "Not counted yet"}."""
    ids = [i["id"] for i in items]
    by_id = {i["id"]: i for i in items}
    result: dict[int, dict | None] = {i: None for i in ids}
    timed = {i: since_by_item[i] for i in ids if since_by_item.get(i) is not None}
    for item_id in ids:
        if item_id not in timed:
            result[item_id] = {"sold_plates": "0", "bought": "0", "wasted": "0",
                               "reason": "Not counted yet"}  # fmt: skip
    if not timed:
        return result
    tz = ZoneInfo(business.timezone)
    now = timezone.now()
    floor = min(timed.values())

    recipes = recipes_by_stock_item(business, list(timed))
    dish_ids = {
        d
        for per_item in recipes.values()
        for d, (status, _q) in per_item.items()
        if status in _USED
    }
    bills: dict[int, Series] = defaultdict(Series)
    manual: dict[int, Series] = defaultdict(Series)
    if dish_ids:
        base = Sale.objects.filter(business=business, sell_item_id__in=dish_ids, is_deleted=False)
        for dish_id, at, qty in (
            base.exclude(source=SaleSource.MANUAL)
            .filter(created_at__gt=floor, created_at__lte=now)
            .values_list("sell_item_id", "created_at", "quantity")
        ):
            bills[dish_id].add(at, qty)
        for dish_id, day, total in (
            base.filter(
                source=SaleSource.MANUAL, business_date__gte=timezone.localtime(floor, tz).date()
            )
            .values_list("sell_item_id", "business_date")
            .annotate(total=Sum("quantity"))
        ):
            manual[dish_id].add(day, total)
        for series in (*bills.values(), *manual.values()):
            series.finish()

    bought_rows: dict[int, list] = defaultdict(list)
    for item_id, qty, at in PurchaseLine.objects.filter(
        stock_item_id__in=list(timed),
        purchase__is_deleted=False,
        purchase__purchase_date_time__gt=floor,
        purchase__purchase_date_time__lte=now,
    ).values_list("stock_item_id", "quantity", "purchase__purchase_date_time"):
        bought_rows[item_id].append((at, qty))
    wasted_rows: dict[int, list] = defaultdict(list)
    for item_id, qty, at in WastageEntry.objects.filter(
        stock_item_id__in=list(timed), is_deleted=False, recorded_at__gt=floor, recorded_at__lte=now
    ).values_list("stock_item_id", "quantity", "recorded_at"):
        wasted_rows[item_id].append((at, qty))

    for item_id, since in timed.items():
        start_day = timezone.localtime(since, tz).date()
        end_day = timezone.localtime(now, tz).date()
        plates = ZERO
        for dish_id in recipes.get(item_id, {}):
            if dish_id in manual:
                plates += manual[dish_id].between(start_day, end_day, low_open=False)
            if dish_id in bills:
                plates += bills[dish_id].between(since, now, low_open=True)
        bought = sum((q for at, q in bought_rows.get(item_id, []) if at > since), ZERO)
        wasted = sum((q for at, q in wasted_rows.get(item_id, []) if at > since), ZERO)
        if plates <= ZERO and bought <= ZERO and wasted <= ZERO:
            continue
        item = by_id[item_id]
        parts = []
        if plates > ZERO:
            parts.append(
                f"Sold {_trim(plates)}" + (" plates" if bought <= ZERO and wasted <= ZERO else "")
            )
        if bought > ZERO:
            parts.append(f"bought {_bought(item, bought)}")
        if wasted > ZERO:
            parts.append(f"wasted {_amount(item, wasted)}")
        reason = " · ".join(parts)
        result[item_id] = {
            "sold_plates": str(plates),
            "bought": str(bought),
            "wasted": str(wasted),
            "reason": reason[:1].upper() + reason[1:],
        }
    return result
