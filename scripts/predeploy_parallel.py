"""Step 7: 20 parallel prepaid orders against a THROWAWAY database; prints the token numbers and any
errors. Run from backend/ with DATABASE_URL pointing at a throwaway file, e.g.:
  DATABASE_URL=sqlite:///tmp_parallel.sqlite3 python ../scripts/predeploy_parallel.py
On SQLite this proves the numbering under SQLite's write lock only. The Postgres row-lock path
(select_for_update) needs a real Postgres, which this machine does not have."""

import os
import sys
import threading
from decimal import Decimal

import django

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django import db  # noqa: E402

from accounts.models import User  # noqa: E402
from businesses.creation import create_business  # noqa: E402
from orders.prepaid import create_prepaid_order  # noqa: E402
from stock.models import SellItem  # noqa: E402

owner = User.objects.create_user(mobile="9300000001", name="Par Owner", password="x-Pass-1")
business = create_business(user=owner, name="Par Cafe", business_type="cafe")
row = business.settings
row.kitchen_tokens_enabled = True
row.save(update_fields=["kitchen_tokens_enabled"])
item = SellItem.objects.create(
    business=business, name="Tea", selling_price=Decimal("10"), created_by=owner
)

results, errors = [], []


def worker(index):
    try:
        data = {
            "label": f"P{index}",
            "order_type": "takeaway",
            "items": [{"sell_item": item.id, "quantity": "1"}],
            "payment": {"mode": "cash"},
            "idempotency_key": f"par-{index}",
        }
        out = create_prepaid_order(business=business, user=owner, data=data)
        results.append(out["token"].number)
    except Exception as exc:  # noqa: BLE001
        errors.append(repr(exc))
    finally:
        db.connections.close_all()


threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
for t in threads:
    t.start()
for t in threads:
    t.join()

print("PARALLEL numbers:", sorted(results))
print("PARALLEL unique:", len(set(results)) == len(results) == 20)
print("PARALLEL errors:", errors)
