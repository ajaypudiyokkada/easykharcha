from django.db import migrations


def assign(apps, schema_editor):
    """Existing businesses get the five default storage areas, each item a guessed area, and a daily
    list of about 12 items (everything else weekly). Owners change any of it afterwards."""
    from businesses.models import Business
    from stock.count_lists import assign_daily_items
    from stock.storage_areas import assign_missing_areas

    for business in Business.objects.all():
        assign_missing_areas(business)
        assign_daily_items(business)


class Migration(migrations.Migration):
    dependencies = [
        ("stock", "0023_count_lists_areas_spot"),
        ("counts", "0007_count_lists_areas_spot"),
        ("businesses", "0027_count_lists_areas_spot"),
    ]

    operations = [migrations.RunPython(assign, migrations.RunPython.noop)]
