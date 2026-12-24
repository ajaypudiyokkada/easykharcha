"""C1 daily vs weekly: which items an ordinary day's opening and closing list.

`assign_daily_items(business)` picks about 10-15 "daily" items: the ones that matter most by what is on
the shelf (quantity x price) plus what the recipes use (14 days of usage x price), and anything bought
in packs that is a drink or a protein. Everything else becomes "weekly". The owner can change any item
afterwards."""

from decimal import Decimal

from .models import CountFrequency, StockItem

ZERO = Decimal("0")
TARGET_DAILY = 12
MAX_DAILY = 15
_PACK_GROUPS = {"beverages", "meat & eggs"}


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


def assign_daily_items(business, *, target: int = TARGET_DAILY) -> int:
    """Set count_frequency for every active item of the business. Returns how many are daily."""
    items = list(StockItem.objects.filter(business=business, active=True))
    if not items:
        return 0
    values = item_values(business, items)
    scored = [(values[item.id], item) for item in items if not item.is_consumable]
    scored.sort(key=lambda row: (-row[0], row[1].id))

    chosen = {item.id for score, item in scored[:target] if score > ZERO}
    if len(chosen) < min(target, len(scored)) and len(scored) <= MAX_DAILY:
        chosen = {item.id for _score, item in scored}  # too little history to rank: count them all
    elif not chosen:
        chosen = {item.id for _score, item in scored[:target]}
    # Packs of drinks or proteins are daily too.
    packs = {
        item.id
        for _score, item in scored
        if item.pack_size_base_qty and (item.group or "").strip().lower() in _PACK_GROUPS
    }
    chosen |= packs
    if len(chosen) > MAX_DAILY:
        keep = sorted(
            (row for row in scored if row[1].id in chosen),
            key=lambda row: (row[1].id not in packs, -row[0], row[1].id),
        )[:MAX_DAILY]
        chosen = {item.id for _score, item in keep}

    StockItem.objects.filter(business=business, active=True).update(
        count_frequency=CountFrequency.WEEKLY
    )
    StockItem.objects.filter(id__in=chosen).update(count_frequency=CountFrequency.DAILY)
    return len(chosen)
