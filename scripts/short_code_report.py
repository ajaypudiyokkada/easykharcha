"""Reports menu items that share a short code inside one business (dev data check).
Run from backend/:  python ../scripts/short_code_report.py
Read-only: it never changes anything."""

import os
import sys
from collections import defaultdict

import django

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from stock.models import SellItem  # noqa: E402

groups = defaultdict(list)
total = 0
for item in SellItem.objects.exclude(short_code="").order_by("business_id", "id"):
    total += 1
    groups[(item.business_id, item.short_code.lower())].append(item)

print(f"items with a short code: {total}")
dupes = {k: v for k, v in groups.items() if len(v) > 1}
print(f"duplicate groups: {len(dupes)}")
for (business_id, code), items in dupes.items():
    print(f"business {business_id} code '{code}': " + ", ".join(f"#{i.id} {i.name}" for i in items))
for item in SellItem.objects.exclude(short_code="").order_by("business_id", "id")[:20]:
    print(f"  #{item.id} business {item.business_id} '{item.short_code}' {item.name}")
