"""C1 daily vs weekly: which items an ordinary day's opening and closing list.

`assign_daily_items(business)` picks the top 12 "daily" items (never fewer than 8, never more than 15):

    score = what is on the shelf (qty x price) + what recipes used in 14 days (in money when the
            item has a price, else dishes using it x units those dishes sold) + a boost for proteins,
            frozen ready items, canned/bottled drinks and bread.

Kitchen consumables are never picked. An item that is a main item of a best seller is always picked.
Everything else is "weekly". Once the owner changes the list by hand (`daily_list_edited_at`), EK never
re-picks it unless they ask."""

import re
from decimal import Decimal

from django.utils import timezone

from .models import CountFrequency, StockItem

ZERO = Decimal("0")
TARGET_DAILY = 12
MIN_DAILY = 8
MAX_DAILY = 15
# A boosted item ranks with the best plain item however little it has been bought or sold yet: a flat
# amount plus the best plain score. Money still orders the boosted items among themselves.
BOOST_FLAT = Decimal("500")
BOOST_SHARE = Decimal("1")
_WORDS = re.compile(r"[a-z0-9&']+")
_PROTEINS = {
    "chicken", "mutton", "fish", "prawn", "prawns", "paneer", "egg", "eggs", "lamb", "beef", "pork",
}  # fmt: skip
_FROZEN_READY = {
    "momo", "momos", "fries", "nuggets", "nugget", "patty", "patties", "frozen",
}  # fmt: skip
_CANS_BOTTLES = {"can", "cans", "bottle", "bottles", "tin", "pet"}
_BREAD = {"bread", "bun", "buns", "paratha", "pav", "naan", "roti"}


def _price(item: StockItem) -> Decimal:
    return item.usual_price or ZERO


def item_values(business, items) -> dict[int, Decimal]:
    """What each item is worth to the business: what is on the shelf now plus 14 days of recipe usage,
    both times its latest price. 0 for an item with no history."""
    from purchases.models import PurchaseLine

    from .on_hand_batch import USAGE_WINDOW_DAYS, figures

    last_price = {}
    for item_id, price in (
        PurchaseLine.objects.filter(stock_item__business=business, purchase__is_deleted=False)
        .order_by("purchase__purchase_date_time", "id")
        .values_list("stock_item_id", "unit_price")
    ):
        last_price[item_id] = price  # the latest purchase wins (ordered oldest first)
    batch = figures(business, items)
    values = {}
    for item in items:
        price = last_price.get(item.id, _price(item))
        figs = batch.get(item.id)
        on_hand = ZERO
        if figs is not None and figs.estimate is not None:
            on_hand = max(ZERO, figs.estimate["estimate"])
        elif figs is not None and figs.bought_only is not None:
            on_hand = figs.bought_only
        usage = (figs.avg_daily if figs is not None else ZERO) * USAGE_WINDOW_DAYS
        values[item.id] = (on_hand + usage) * price
    return values


def _words(name: str) -> set[str]:
    return set(_WORDS.findall(str(name or "").lower()))


def is_boosted(item: StockItem) -> bool:
    """Proteins, frozen ready items, drinks in cans or bottles, and bread are what a day runs out of."""
    words = _words(item.name)
    if words & (_PROTEINS | _FROZEN_READY | _BREAD):
        return True
    if words & _CANS_BOTTLES:
        return True
    return (item.group or "").strip().lower() == "beverages" and bool(item.pack_size_base_qty)


def recipe_use_scores(business, items) -> dict[int, Decimal]:
    """For an item with no price: how many dishes use it times what those dishes sold in 14 days.
    A small amount per dish keeps dishes that have not sold yet ranked by how many use the item."""
    from datetime import timedelta

    from sales.models import Sale
    from stock.models import SellItemIngredient

    from .on_hand_batch import USAGE_WINDOW_DAYS

    since = timezone.localdate() - timedelta(days=USAGE_WINDOW_DAYS)
    sold = {}
    for sell_item_id, qty in Sale.objects.filter(
        business=business, is_deleted=False, business_date__gte=since
    ).values_list("sell_item_id", "quantity"):
        sold[sell_item_id] = sold.get(sell_item_id, ZERO) + qty
    ids = {item.id for item in items}
    scores: dict[int, Decimal] = {}
    for stock_id, sell_item_id in SellItemIngredient.objects.filter(
        stock_item_id__in=ids, sell_item__active=True
    ).values_list("stock_item_id", "sell_item_id"):
        scores[stock_id] = (
            scores.get(stock_id, ZERO) + sold.get(sell_item_id, ZERO) + Decimal("0.1")
        )
    return scores


def best_seller_main_items(business, limit: int = 3) -> set[int]:
    """Stock items that are a main line (one of the three costliest, not a consumable) of a best
    seller: those are always counted daily."""
    from .best_sellers import best_sellers_for
    from .models import SellItemIngredient

    dish_ids = [row["id"] for row in best_sellers_for(business)["dishes"]]
    if not dish_ids:
        return set()
    by_dish: dict[int, list[tuple[Decimal, int]]] = {}
    for line in SellItemIngredient.objects.filter(
        sell_item_id__in=dish_ids, stock_item__is_consumable=False
    ).select_related("stock_item"):
        price = line.stock_item.usual_price or ZERO
        by_dish.setdefault(line.sell_item_id, []).append(
            (line.quantity * price, line.stock_item_id)
        )
    main: set[int] = set()
    for lines in by_dish.values():
        lines.sort(key=lambda row: (-row[0], row[1]))
        main.update(stock_id for _cost, stock_id in lines[:limit])
    return main


def pick_daily_items(business, items) -> set[int]:
    """The ids EK would count every day, from the scoring in the module docstring."""
    eligible = [item for item in items if not item.is_consumable]
    if not eligible:
        return set()
    values = item_values(business, eligible)
    fallback = recipe_use_scores(business, eligible)
    base = {}
    for item in eligible:
        score = values[item.id]
        if (item.usual_price or ZERO) <= ZERO and score <= ZERO:
            score = fallback.get(item.id, ZERO)
        base[item.id] = score
    boost = BOOST_FLAT + BOOST_SHARE * max(base.values(), default=ZERO)
    scores = {item.id: base[item.id] + (boost if is_boosted(item) else ZERO) for item in eligible}
    forced = best_seller_main_items(business) & set(scores)
    order = sorted(scores, key=lambda item_id: (-scores[item_id], item_id))
    chosen = [item_id for item_id in order if item_id in forced][:MAX_DAILY]
    for item_id in order:
        if len(chosen) >= TARGET_DAILY:
            break
        if item_id not in chosen and scores[item_id] > ZERO:
            chosen.append(item_id)
    for item_id in order:  # too little history to rank: top up to the minimum by order
        if len(chosen) >= min(MIN_DAILY, len(order)):
            break
        if item_id not in chosen:
            chosen.append(item_id)
    return set(chosen)


def assign_daily_items(business, *, force: bool = False) -> int:
    """Set count_frequency for every active item of the business. Returns how many are daily.
    A list the owner has edited is left alone unless `force` (the owner asked EK to pick again)."""
    items = list(StockItem.objects.filter(business=business, active=True))
    if not items:
        return 0
    settings = business.settings
    settings.refresh_from_db()  # an edit made in another request must be seen
    if settings.daily_list_edited_at and not force:
        return sum(1 for item in items if item.count_frequency == CountFrequency.DAILY)
    chosen = pick_daily_items(business, items)
    StockItem.objects.filter(business=business, active=True).update(
        count_frequency=CountFrequency.WEEKLY
    )
    StockItem.objects.filter(id__in=chosen).update(count_frequency=CountFrequency.DAILY)
    if force and settings.daily_list_edited_at:
        settings.daily_list_edited_at = None
        settings.save(update_fields=["daily_list_edited_at"])
    return len(chosen)


def mark_daily_list_edited(business) -> None:
    """The owner changed the list by hand: EK stops re-picking it."""
    settings = business.settings
    settings.daily_list_edited_at = timezone.now()
    settings.save(update_fields=["daily_list_edited_at"])
