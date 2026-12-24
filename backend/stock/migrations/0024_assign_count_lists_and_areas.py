from django.db import migrations


def assign(apps, schema_editor):
    """Existing businesses get the five default storage areas and each item a guessed area. (It used
    to pick a daily list too; the owner now picks that themselves, so it no longer does.)"""
    from businesses.models import Business
    from stock.storage_areas import assign_missing_areas

    for business in Business.objects.all():
        assign_missing_areas(business)


class Migration(migrations.Migration):
    dependencies = [
        ("stock", "0023_count_lists_areas_spot"),
        ("counts", "0007_count_lists_areas_spot"),
        ("businesses", "0027_count_lists_areas_spot"),
    ]

    operations = [migrations.RunPython(assign, migrations.RunPython.noop)]
