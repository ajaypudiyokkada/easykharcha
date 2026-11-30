"""Step 89: seeds the offered business types and the GST rate table. Every business type already in use
gets a row too (inactive unless offered), so no existing business breaks."""

from datetime import date
from decimal import Decimal

from django.db import migrations

SOURCE = "Source: CBIC notification 15/2025-Central Tax (Rate) and GST Council 2025 changes (as of 2026-11-30). Confirm with your CA."

OFFERED = [
    ("restaurant", "Restaurant", 10, False, "restaurant_cafe"),
    ("cafe", "Cafe", 20, False, "restaurant_cafe"),
    ("cloud_kitchen", "Cloud kitchen", 30, False, "cloud_kitchen"),
]
# Not offered at signup yet (turned on in the admin when stays are supported).
INACTIVE = [("home_stay", "Home stay", 40, True, "restaurant_cafe")]
LEGACY_LABELS = {
    "restaurant_cafe": "Restaurant or cafe",
    "bakery_sweets": "Bakery or sweets",
    "tiffin_catering": "Tiffin or catering",
    "homestay": "Homestay",
    "small_manufacturing": "Small manufacturing",
    "home_business": "Home business",
    "pack_repack_shop": "Shop that packs or repacks",
    "other": "Other",
}


def seed(apps, schema_editor):
    Option = apps.get_model("businesses", "BusinessTypeOption")
    Business = apps.get_model("businesses", "Business")
    Rule = apps.get_model("businesses", "GstRule")

    for key, label, order, stay, template in OFFERED:
        Option.objects.get_or_create(
            key=key,
            defaults={"label": label, "active": True, "sort_order": order,
                      "ingredient_template": template, "has_stay": stay},
        )
    for key, label, order, stay, template in INACTIVE:
        Option.objects.get_or_create(
            key=key,
            defaults={"label": label, "active": False, "sort_order": order,
                      "ingredient_template": template, "has_stay": stay},
        )
    used = set(Business.objects.exclude(business_type="").values_list("business_type", flat=True))
    for key in sorted(used):
        Option.objects.get_or_create(
            key=key,
            defaults={
                "label": LEGACY_LABELS.get(key, key.replace("_", " ").capitalize()),
                "active": False,
                "sort_order": 100,
                "ingredient_template": key,
            },
        )

    start = date(2025, 9, 22)
    base = {"effective_from": start}
    Rule.objects.create(
        tax_class="food", rate_percent=Decimal("5.00"), sac_code="996331", itc_allowed=False,
        note=f"Restaurant service, all business types. {SOURCE}", **base,
    )
    Rule.objects.create(
        tax_class="food", rate_percent=Decimal("18.00"), sac_code="996331", itc_allowed=True,
        requires_specified_premises=True,
        note=f"Food at specified premises (used when the business is flagged). {SOURCE}", **base,
    )
    for lo, lo_inc, hi, hi_inc, rate, itc in [
        (Decimal("0"), True, Decimal("1000"), True, "0.00", False),
        (Decimal("1000"), False, Decimal("7500"), False, "5.00", False),
        (Decimal("7500"), True, None, False, "18.00", True),
    ]:
        Rule.objects.create(
            business_type="home_stay", tax_class="stay", sac_code="996311",
            min_unit_rate=lo, min_inclusive=lo_inc, max_unit_rate=hi, max_inclusive=hi_inc,
            rate_percent=Decimal(rate), itc_allowed=itc,
            note=f"Accommodation, unit rate per night. {SOURCE}", **base,
        )


class Migration(migrations.Migration):
    dependencies = [("businesses", "0012_business_types_gst")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
