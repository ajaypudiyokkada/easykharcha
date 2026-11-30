"""Step 89: GSTIN validation (format only, never the GST portal; mirrored by mobile/src/forms/gst.ts) and
the GST rate resolver over the admin-editable GstRule table. Always confirm rates with an accountant."""

import re
from datetime import date
from decimal import Decimal

from django.db.models import Q

GSTIN_MESSAGE = "Enter a valid GSTIN"

_FORMAT = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
# State / UT codes: 01-38 (28 is the old Andhra Pradesh code, still on older registrations), 97, 99.
STATE_CODES = {f"{n:02d}" for n in range(1, 39)} | {"97", "99"}


def gstin_check_char(first14: str) -> str:
    """The checksum character for the first 14 characters (base-36, factors 1, 2, 1, 2 ...)."""
    total = 0
    for index, char in enumerate(first14):
        product = _ALPHABET.index(char) * (2 if index % 2 else 1)
        total += product // 36 + product % 36
    return _ALPHABET[(36 - total % 36) % 36]


def clean_gstin(raw) -> str | None:
    """Trimmed, upper-case GSTIN, or None when the format, state code or checksum is wrong."""
    value = str(raw or "").strip().upper()
    if not _FORMAT.match(value) or value[:2] not in STATE_CODES:
        return None
    return value if gstin_check_char(value[:14]) == value[14] else None


def state_code_of(gstin: str) -> str:
    return gstin[:2]


def template_for(business_type: str) -> str:
    """The ingredient / sector list a business type uses (BusinessTypeOption.ingredient_template);
    a type with no row keeps its own key."""
    from .models import BusinessTypeOption

    row = BusinessTypeOption.objects.filter(key=business_type).only("ingredient_template").first()
    return row.ingredient_template if row else business_type


def _in_slab(rule, rate: Decimal) -> bool:
    if rule.min_unit_rate is not None:
        if rate < rule.min_unit_rate or (rate == rule.min_unit_rate and not rule.min_inclusive):
            return False
    if rule.max_unit_rate is not None:
        if rate > rule.max_unit_rate or (rate == rule.max_unit_rate and not rule.max_inclusive):
            return False
    return True


def resolve_gst_rate(business, tax_class: str, unit_rate=None, on_date: date | None = None) -> dict:
    """The GST rate for `tax_class` ("food" or "stay") on `on_date` (default today): rate_percent, SAC,
    the CGST and SGST halves, ITC (information) and the rule id; None when no rule applies. A rule for
    the business's own type beats one for every type; food at a specified premises (the business's
    gst_specified_premises) uses the rules flagged for it."""
    from .models import GstRule

    on_date = on_date or date.today()
    settings_row = getattr(business, "settings", None)
    specified = bool(settings_row and settings_row.gst_specified_premises)
    rules = GstRule.objects.filter(tax_class=tax_class, effective_from__lte=on_date).filter(
        Q(effective_to__isnull=True) | Q(effective_to__gte=on_date)
    )
    rules = rules.filter(Q(business_type="") | Q(business_type=business.business_type))
    if tax_class == "food":
        rules = rules.filter(requires_specified_premises=specified)
    rate = Decimal(str(unit_rate)) if unit_rate is not None else None
    candidates = [
        r for r in rules if tax_class != "stay" or (rate is not None and _in_slab(r, rate))
    ]
    if not candidates:
        return {"rate_percent": None, "sac_code": "", "cgst": None, "sgst": None, "rule_id": None}
    best = max(candidates, key=lambda r: (r.business_type != "", r.effective_from))
    half = (best.rate_percent / 2).quantize(Decimal("0.01"))
    return {
        "rate_percent": best.rate_percent,
        "sac_code": best.sac_code,
        "cgst": half,
        "sgst": best.rate_percent - half,
        "itc_allowed": best.itc_allowed,
        "rule_id": best.id,
    }
