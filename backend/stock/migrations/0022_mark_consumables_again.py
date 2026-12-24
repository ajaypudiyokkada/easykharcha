from django.db import migrations


def mark_consumables(apps, schema_editor):
    """Water is always a consumable, oil is one unless it is a dish's only line, and garlic, ginger,
    onion, cumin and coriander powders are staples. Only ever marks; nothing is un-marked."""
    from stock.consumables import mark_existing_consumables

    mark_existing_consumables(
        apps.get_model("stock", "StockItem"),
        apps.get_model("stock", "SellItemIngredient"),
        apps.get_model("stock", "SellItem"),
    )


class Migration(migrations.Migration):
    dependencies = [("stock", "0021_size_groups")]

    operations = [migrations.RunPython(mark_consumables, migrations.RunPython.noop)]
