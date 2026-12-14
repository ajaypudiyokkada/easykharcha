from django.db import migrations


def clear_bottle_pack_sizes(apps, schema_editor):
    """Setup UX step 2: a bottle item's pack size used to be display-only (the liquid size, e.g.
    750 ml) and never touched stock maths. Bottles now take real packs (1 crate = 24 bottles), so
    those old numbers are cleared rather than silently becoming "750 bottles per pack". No stock
    quantity, purchase, count or wastage row is touched."""
    StockItem = apps.get_model("stock", "StockItem")
    StockItem.objects.filter(unit="bottle", pack_size_base_qty__isnull=False).update(
        pack_size_base_qty=None
    )


class Migration(migrations.Migration):
    dependencies = [("stock", "0015_pack_name")]
    operations = [migrations.RunPython(clear_bottle_pack_sizes, migrations.RunPython.noop)]
