import re

from django.db import migrations

# The shelf guess this migration replaces. An item whose shelf is not what this guessed was placed by
# a person, so it is marked and the new guess never moves it.
_WORDS = re.compile(r"[a-z0-9&']+")
_OLD_DRINKS = {
    "can", "cans", "bottle", "bottles", "water", "coke", "cola", "pepsi", "sprite", "fanta",
    "soda", "juice", "beverage", "beverages", "drink", "drinks", "tetra",
}  # fmt: skip
_OLD_FROZEN = {
    "frozen", "chicken", "mutton", "lamb", "fish", "prawn", "prawns", "beef", "pork", "meat",
    "nuggets", "momos", "wings", "sausage", "ice",
}  # fmt: skip
_OLD_FRIDGE = {
    "milk", "curd", "yogurt", "paneer", "cheese", "butter", "cream", "egg", "eggs", "mayo",
    "mayonnaise", "ketchup", "sauce", "sauces", "dip", "lettuce", "tomato", "onion", "potato",
    "cabbage", "carrot", "capsicum", "garlic", "ginger", "coriander", "mint", "lemon", "chilli",
    "vegetable", "vegetables", "dairy", "marinade", "chutney",
}  # fmt: skip


def _old_guess(name, group):
    words = set(_WORDS.findall(str(name or "").lower()))
    group_key = str(group or "").strip().lower()
    if group_key == "beverages" or words & _OLD_DRINKS:
        return "drinks counter"
    if "egg" in words or "eggs" in words:
        return "fridge"
    if group_key == "meat & eggs" or words & _OLD_FROZEN:
        return "freezer"
    if group_key in {"dairy", "vegetables"} or words & _OLD_FRIDGE:
        return "fridge"
    if group_key in {"groceries & dry goods", "packaging"}:
        return "dry store"
    return "dry store" if words else "other"


def repick(apps, schema_editor):
    from businesses.models import Business
    from stock.count_lists import assign_daily_items
    from stock.models import StockItem
    from stock.storage_areas import reguess_areas

    AuditLog = apps.get_model("audit", "AuditLog")
    edited_ids = set(
        AuditLog.objects.filter(action="count_list.update").values_list("business_id", flat=True)
    )
    for business in Business.objects.all():
        settings = business.settings
        # A list an owner already saved by hand stays theirs.
        if business.id in edited_ids and not settings.daily_list_edited_at:
            first = (
                AuditLog.objects.filter(business_id=business.id, action="count_list.update")
                .order_by("created_at")
                .first()
            )
            settings.daily_list_edited_at = first.created_at
            settings.save(update_fields=["daily_list_edited_at"])
        for item in StockItem.objects.filter(business=business, storage_area__isnull=False):
            if item.storage_area.name.strip().lower() != _old_guess(item.name, item.group):
                StockItem.objects.filter(id=item.id).update(storage_area_by_owner=True)
        reguess_areas(business)
        assign_daily_items(business)


class Migration(migrations.Migration):
    dependencies = [
        ("stock", "0025_daily_list_edited_and_shelf_by_owner"),
        ("businesses", "0028_daily_list_edited_and_shelf_by_owner"),
        ("audit", "0001_initial"),
    ]

    operations = [migrations.RunPython(repick, migrations.RunPython.noop)]
