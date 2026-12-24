"""R2 "Set up your best sellers": the top 10 made-here dishes by sales value over the last 30 days
(falling back to the menu scan's best-seller order, then menu order, while there are no sales), and how
many of them already have a recipe. Home's recipe nudges point at these ten until they are done."""

from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db.models import Count, Q, Sum
from django.utils import timezone

from sales.models import Sale

TOP_COUNT = 10
WINDOW_DAYS = 30
ZERO = Decimal("0")


def made_dishes(business):
    """Active dishes made here, each with how many main items it has: a stock item that is not a
    kitchen consumable, or a batch recipe. One main item is enough to count as set up."""
    return (
        business.sell_items.filter(active=True)
        .exclude(item_kind="bought")
        .annotate(
            n_main=Count(
                "ingredients", filter=Q(ingredients__stock_item__is_consumable=False), distinct=True
            ),
            n_base=Count("bases", distinct=True),
        )
        .order_by("id")
    )


def is_set_up(dish) -> bool:
    return dish.n_main > 0 or dish.n_base > 0


def _scan_best_seller_ids(business) -> list[int]:
    from ai.models import EkSetupRun, EkSetupRunStatus

    run = (
        EkSetupRun.objects.filter(business=business, status=EkSetupRunStatus.DONE)
        .order_by("-id")
        .first()
    )
    if run is None or not run.result:
        return []
    return [row["dish_id"] for row in run.result.get("best_sellers", []) if row.get("dish_id")]


def best_sellers_for(business) -> dict:
    dishes = list(made_dishes(business))
    by_id = {dish.id: dish for dish in dishes}
    today = timezone.localtime(timezone.now(), ZoneInfo(business.timezone)).date()
    sold = {
        row["sell_item_id"]: row["total"] or ZERO
        for row in Sale.objects.filter(
            business=business,
            is_deleted=False,
            business_date__gte=today - timedelta(days=WINDOW_DAYS - 1),
            business_date__lte=today,
            sell_item_id__in=list(by_id),
        )
        .values("sell_item_id")
        .annotate(total=Sum("amount"))
    }
    sold = {dish_id: total for dish_id, total in sold.items() if total > ZERO}
    total_sales = sum(sold.values(), ZERO)

    ranked = sorted(sold, key=lambda dish_id: (-sold[dish_id], dish_id))
    scan_order = [d for d in _scan_best_seller_ids(business) if d in by_id and d not in sold]
    menu_order = [d.id for d in dishes if d.id not in sold and d.id not in scan_order]
    order = (ranked + scan_order + menu_order)[:TOP_COUNT]

    if ranked:
        basis = "sales"
    elif scan_order:
        basis = "best_seller"
    else:
        basis = "menu"

    rows = []
    for dish_id in order:
        dish = by_id[dish_id]
        share = round(sold[dish_id] / total_sales * 100) if dish_id in sold else None
        rows.append(
            {
                "id": dish.id,
                "name": dish.name,
                "group": dish.group,
                "price": str(dish.selling_price),
                "share_pct": share,
                "set_up": is_set_up(dish),
            }
        )
    top_sales = sum((sold.get(dish_id, ZERO) for dish_id in order), ZERO)
    done = sum(1 for row in rows if row["set_up"])
    return {
        "basis": basis,
        "dishes": rows,
        "done": done,
        "total": len(rows),
        "top_share_pct": round(top_sales / total_sales * 100) if total_sales > ZERO else None,
        "others": max(0, len(dishes) - len(rows)),
        "all_top_done": bool(rows) and done == len(rows),
        "next_dish_id": next((row["id"] for row in rows if not row["set_up"]), None),
        "needs_recipe_total": sum(1 for dish in dishes if not is_set_up(dish)),
    }
