from django.db import migrations


def mark_consumables(apps, schema_editor):
    """Existing items that are plainly salt, spices, oil, sauces, garnish or water become kitchen
    consumables (the owner can untick any of them). Uses the same word list as new items."""
    from stock.consumables import guess_consumable

    StockItem = apps.get_model("stock", "StockItem")
    SellItemIngredient = apps.get_model("stock", "SellItemIngredient")
    # An item that is a dish's only line, or its biggest line (the main item), is never marked: that
    # dish keeps its recipe whatever the word list says.
    best: dict[int, tuple] = {}
    for sell_item_id, stock_item_id, quantity in SellItemIngredient.objects.values_list(
        "sell_item_id", "stock_item_id", "quantity"
    ):
        if sell_item_id not in best or quantity > best[sell_item_id][0]:
            best[sell_item_id] = (quantity, stock_item_id)
    protected = {stock_item_id for _quantity, stock_item_id in best.values()}
    ids = [
        item_id
        for item_id, name in StockItem.objects.values_list("id", "name")
        if item_id not in protected and guess_consumable(name)
    ]
    if ids:
        StockItem.objects.filter(id__in=ids).update(is_consumable=True)

    # A made-here dish is set up once it has one main item. One whose recipe is only salt, spices, oil
    # and the like goes back to "Recipe needed" (its lines are kept).
    SellItem = apps.get_model("stock", "SellItem")
    only_consumables = (
        SellItem.objects.filter(item_kind="made", recipe_status="confirmed")
        .filter(ingredients__isnull=False)
        .exclude(ingredients__stock_item__is_consumable=False)
        .exclude(bases__isnull=False)
        .distinct()
    )
    SellItem.objects.filter(id__in=list(only_consumables.values_list("id", flat=True))).update(
        recipe_status="none"
    )


class Migration(migrations.Migration):
    dependencies = [("stock", "0019_stockitem_is_consumable")]

    operations = [migrations.RunPython(mark_consumables, migrations.RunPython.noop)]
