"""Step 78: what counts as REAL history for a stock item — the one definition behind both "its unit
can't be changed" and "it can't be deleted, only hidden".

Real history is a purchase, a counted quantity, a wastage entry, or a sale of a dish that uses the
item. NOT history: a skipped / not-sure count line (the starting-stock count submits one for every
item the owner didn't touch) and a recipe or batch link by itself (a menu read creates those)."""

from counts.models import CountLine, CountLineState
from purchases.models import PurchaseLine
from sales.models import Sale
from wastage.models import WastageEntry

from .models import SellItem, StockItem

REASON_LABELS = {
    "purchases": "purchases",
    "counts": "counts",
    "wastage": "wastage records",
    "sales": "sales",
}


def history_reasons(item: StockItem) -> list[str]:
    reasons = []
    # Any purchase or wastage row, even a soft-deleted one: the row still points at the item.
    if PurchaseLine.objects.filter(stock_item=item).exists():
        reasons.append("purchases")
    if CountLine.objects.filter(
        stock_item=item, state=CountLineState.COUNTED, counted_qty__isnull=False
    ).exists():
        reasons.append("counts")
    if WastageEntry.objects.filter(stock_item=item).exists():
        reasons.append("wastage")
    if _has_sales(item):
        reasons.append("sales")
    return reasons


def _has_sales(item: StockItem) -> bool:
    """A recorded sale of any dish that uses the item, directly or through a batch recipe."""
    direct = SellItem.objects.filter(ingredients__stock_item=item)
    through_base = SellItem.objects.filter(bases__base__ingredients__stock_item=item)
    sell_item_ids = set(direct.values_list("id", flat=True)) | set(
        through_base.values_list("id", flat=True)
    )
    if not sell_item_ids:
        return False
    return Sale.objects.filter(sell_item_id__in=sell_item_ids, is_deleted=False).exists()


def reasons_sentence(reasons: list[str]) -> str:
    """["purchases", "counts"] -> "purchases and counts"."""
    labels = [REASON_LABELS[r] for r in reasons]
    if len(labels) <= 1:
        return "".join(labels)
    return ", ".join(labels[:-1]) + " and " + labels[-1]
