"""Pre-deploy helper for scripts/gst_release_try.mjs (works on the database DATABASE_URL points at, i.e.
a COPY): python scripts/gst_release_helper.py <break-setup|break-rate|restore-rate> <business_id>."""

import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from businesses.models import BusinessSettings, GstRule  # noqa: E402

action, business_id = sys.argv[1], int(sys.argv[2])
if action == "break-setup":  # GST on, but the GSTIN is missing
    BusinessSettings.objects.filter(business_id=business_id).update(bill_gstin="")
elif action == "break-rate":  # no food rule is active any more
    GstRule.objects.filter(tax_class="food").update(effective_to=date(2020, 1, 1))
elif action == "restore-rate":
    GstRule.objects.filter(tax_class="food").update(effective_to=None)
else:
    raise SystemExit(f"unknown action {action}")
print("ok")
