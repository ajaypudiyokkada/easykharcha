"""Items sold as bought (a brownie a café buys ready-made and resells): one sell item linked 1:1 to
a stock item of the same name, one unit used per sale.

Shared by three callers so they follow the same rules: the Edit item sheet's "How do you sell it?"
switch (SellItemDetailView.patch), the What-you-sell list's "Mark as sold as bought" (several at once)
and the menu-scan review's "Bought" toggle (sell-items/bulk/). Cost, counts and the closing gap need
nothing special: the 1:1 line makes a bought item an ordinary recipe of one ingredient.
"""

from decimal import Decimal

from django.db import transaction
from rest_framework.exceptions import APIException, ValidationError

from .low_stock import default_category_for
from .models import ItemKind, RecipeStatus, SellItem, SellItemIngredient, StockItem

ONE = Decimal("1")
DEFAULT_UNIT = "piece"
COUNT_FAMILY = "count"


class RecipeInTheWay(APIException):
    """HTTP 409. The item has a recipe and the caller has not said it may be removed."""

    status_code = 409
    default_code = "recipe_exists"
    default_detail = "This item has a recipe. Remove its recipe to sell it as bought."


def has_recipe(item: SellItem) -> bool:
    return item.ingredients.exists() or item.bases.exists()


def stock_item_for(business, user, name: str, group: str, bought: dict | None) -> StockItem:
    """The stock item a bought item sells from: the business's own item of the same name
    (case-insensitive, turned-off ones too, which are switched back on), else a new one in the
    chosen unit (piece when none is given). A same-named item stocked by weight or volume cannot be
    sold one at a time, so that is refused in plain words instead of silently counting 1 g."""
    bought = bought or {}
    if bought.get("stock_item"):
        chosen = business.stock_items.filter(id=bought["stock_item"]).first()
        if chosen is None:
            raise ValidationError({"bought": "Choose a stock item from this business."})
        existing = chosen
    else:
        existing = business.stock_items.filter(name__iexact=name).first()
    if existing is not None:
        if existing.unit_family != COUNT_FAMILY:
            raise ValidationError(
                {
                    "bought": (
                        f"{existing.name} is stocked by {existing.unit}, so it can't be sold one at "
                        "a time. Rename one of them or turn one off."
                    )
                }
            )
        if not existing.active:
            existing.active = True
            existing.save(update_fields=["active"])
        return existing
    return StockItem.objects.create(
        business=business,
        created_by=user,
        name=name,
        unit=bought.get("unit", DEFAULT_UNIT),
        unit_family=bought.get("unit_family", COUNT_FAMILY),
        pack_size_base_qty=bought.get("pack_size_base_qty"),
        pack_name=bought.get("pack_name", "pack"),
        usual_price=bought.get("usual_price"),
        group=group,
        low_stock_category=default_category_for(False),
    )


def make_bought(
    business,
    user,
    item: SellItem,
    *,
    name: str | None = None,
    bought: dict | None = None,
    remove_recipe: bool = False,
) -> StockItem:
    """Turn a made dish into a sold-as-bought item. Call inside a transaction: the checks come
    first, so a refusal leaves the item as it was. `name` is the item's name after this save."""
    if has_recipe(item) and not remove_recipe:
        raise RecipeInTheWay()
    stock_item = stock_item_for(business, user, name or item.name, item.group, bought)
    item.ingredients.all().delete()
    item.bases.all().delete()
    SellItemIngredient.objects.create(sell_item=item, stock_item=stock_item, quantity=ONE)
    item.item_kind = ItemKind.BOUGHT
    item.recipe_status = RecipeStatus.CONFIRMED
    return stock_item


def mark_many_bought(business, user, items, *, remove_recipe: bool) -> tuple[list, list]:
    """Mark several items at once. Each item is its own all-or-nothing step, so one that cannot
    switch (it has a recipe nobody agreed to remove, or its name clashes with a weighed stock item)
    is listed with the reason and the rest still go through. Returns (marked, skipped)."""
    marked, skipped = [], []
    for item in items:
        if item.item_kind == ItemKind.BOUGHT:
            continue
        try:
            with transaction.atomic():
                make_bought(business, user, item, remove_recipe=remove_recipe)
                item.save(update_fields=["item_kind", "recipe_status"])
        except RecipeInTheWay:
            skipped.append({"id": item.id, "name": item.name, "reason": "Has a recipe."})
            continue
        except ValidationError as exc:
            detail = exc.detail.get("bought") if isinstance(exc.detail, dict) else None
            reason = str(detail[0] if isinstance(detail, list) else detail or "Can't switch.")
            skipped.append({"id": item.id, "name": item.name, "reason": reason})
            continue
        marked.append(item)
    return marked, skipped
