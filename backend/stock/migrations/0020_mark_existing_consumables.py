from django.db import migrations


def mark_consumables(apps, schema_editor):
    """Existing items that are plainly kitchen staples become consumables (the owner can untick any of
    them). The rules live in stock/consumables.py; 0022 runs them again for databases that had run an
    earlier version of this step."""
    from stock.consumables import mark_existing_consumables

    mark_existing_consumables(
        apps.get_model("stock", "StockItem"),
        apps.get_model("stock", "SellItemIngredient"),
        apps.get_model("stock", "SellItem"),
    )


class Migration(migrations.Migration):
    dependencies = [("stock", "0019_stockitem_is_consumable")]

    operations = [migrations.RunPython(mark_consumables, migrations.RunPython.noop)]
