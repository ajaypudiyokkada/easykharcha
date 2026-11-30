"""Step 14: independent money cross-check. Creates 5 fixed GST invoices through the real service on the
database DATABASE_URL points at (a COPY), recomputes CGST, SGST and the total with plain integer
paise maths (not the app's code path) and compares with what was stored. Run:
    python scripts/gst_money_check.py"""

import os
import random
import sys
from decimal import Decimal
from fractions import Fraction

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from accounts.models import User  # noqa: E402
from businesses.creation import create_business  # noqa: E402
from businesses.gst import gstin_check_char  # noqa: E402
from invoices.service import create_invoice  # noqa: E402
from stock.models import SellItem  # noqa: E402


def paise(value) -> int:
    return int((Decimal(str(value)) * 100).to_integral_value())


def half_up(fraction: Fraction) -> int:
    """Round a non-negative Fraction of paise half-up to a whole number of paise."""
    return int(fraction + Fraction(1, 2)) if fraction >= 0 else 0


user = User.objects.create_user(
    mobile="9" + "".join(random.choices("0123456789", k=9)), name="Money Check", password="Kharcha1234!"
)
business = create_business(user=user, name="Money Check Biz", business_type="cafe")
base = "29ABCDE1234F1Z"
row = business.settings
row.gst_enabled = True
row.gst_registered_name = "Money Check Pvt Ltd"
row.bill_gstin = base + gstin_check_char(base)
row.gst_state_code = "29"
row.save()

# (label, [(quantity, rate)], composition)
CASES = [
    ("1,000 at 5%", [("1", "1000.00")], False),
    ("odd paise 220.49", [("3", "33.33"), ("1", "120.50")], False),
    ("tiny 0.10", [("1", "0.10")], False),
    ("7 x 13.37", [("7", "13.37")], False),
    ("composition: no tax", [("2", "99.99")], True),
]
differences = 0
for number, (label, lines, composition) in enumerate(CASES):
    row.gst_composition = composition
    row.save()
    items = []
    for position, (quantity, rate) in enumerate(lines):
        item = SellItem.objects.create(
            business=business, created_by=user, name=f"Item {number}-{position}", selling_price=Decimal(rate)
        )
        items.append({"sell_item": item.id, "quantity": quantity, "rate": rate})
    invoice, _ = create_invoice(
        business=business, user=user, data={"sale_date": "2026-04-01", "lines": items}
    )
    taxable = sum(paise(Decimal(q) * Decimal(r)) for q, r in lines)
    rate_percent = Fraction(0) if composition else Fraction(5)
    half = half_up(Fraction(taxable) * rate_percent / 200)
    expect_tax = 2 * half
    stored_tax = paise(invoice.tax_amount)
    stored_total = paise(invoice.total)
    cgst = paise(invoice.tax_summary[0]["cgst"]) if invoice.tax_summary else 0
    sgst = paise(invoice.tax_summary[0]["sgst"]) if invoice.tax_summary else 0
    ok = (cgst, sgst, stored_tax, stored_total) == (half, half, expect_tax, taxable + expect_tax)
    differences += 0 if ok else 1
    print(
        f"{'OK  ' if ok else 'DIFF'} {label}: taxable {taxable / 100:.2f}, CGST {cgst / 100:.2f}, "
        f"SGST {sgst / 100:.2f}, total {stored_total / 100:.2f} (expected {half / 100:.2f} each, "
        f"total {(taxable + expect_tax) / 100:.2f})"
    )
print("money cross-check:", "no differences" if differences == 0 else f"{differences} difference(s)")
sys.exit(1 if differences else 0)
