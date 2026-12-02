"""Step 7: throwaway accounts for the pre-deploy browser pass, and their clean-up.

Run from backend/ (uses whatever DATABASE_URL the backend uses, so point it at a throwaway database
if you do not want these rows in the dev database):
  python ../scripts/predeploy_seed.py            # create
  python ../scripts/predeploy_seed.py --cleanup  # delete them again

Creates one business "Predeploy Cafe" (café, Kitchen tokens on) with an Owner, a Manager, a Head chef
with the Kitchen flag, a Service staff and a Helper without the flag. Mobile numbers are all 99900000xx
and the secrets are throwaway values printed nowhere."""

import json
import os
import sys
import tempfile
from decimal import Decimal

import django

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.utils import timezone  # noqa: E402

from accounts.models import User  # noqa: E402
from businesses.admin import delete_business_and_its_data  # noqa: E402
from businesses.creation import create_business  # noqa: E402
from businesses.models import Access, Business  # noqa: E402
from rest_framework_simplejwt.tokens import RefreshToken  # noqa: E402
from stock.models import SellItem  # noqa: E402

PREFIX = "99900000"
PEOPLE = [
    ("01", "Pre Owner", "owner", False, False),
    ("02", "Pre Manager", "manager", False, False),
    ("03", "Pre Chef", "head_chef", True, True),
    ("04", "Pre Server", "service", False, True),
    ("05", "Pre Helper", "helper", False, True),
]
OWNER_SECRET = "Predeploy#1234"
PIN = "4827"


def cleanup():
    for business in Business.objects.filter(name="Predeploy Cafe", created_by__mobile__startswith=PREFIX):
        delete_business_and_its_data(business)
    deleted, _ = User.objects.filter(mobile__startswith=PREFIX).delete()
    print(f"cleanup: removed throwaway users/rows ({deleted})")


def seed():
    cleanup()
    owner = User.objects.create_user(mobile=PREFIX + "01", name="Pre Owner", password=OWNER_SECRET)
    business = create_business(user=owner, name="Predeploy Cafe", business_type="cafe")
    business.onboarding_completed_at = timezone.now()
    business.onboarding_step = 7
    business.save(update_fields=["onboarding_completed_at", "onboarding_step"])
    row = business.settings
    row.kitchen_tokens_enabled = True
    row.day_starts_hour = 0
    row.save(update_fields=["kitchen_tokens_enabled", "day_starts_hour"])
    for name, price in (("Tea", "100"), ("Cake", "50"), ("Samosa", "20")):
        SellItem.objects.create(
            business=business, name=name, selling_price=Decimal(price), created_by=owner
        )
    for suffix, name, role, flag, uses_pin in PEOPLE[1:]:
        user = User.objects.create_user(
            mobile=PREFIX + suffix,
            name=name,
            password=PIN if uses_pin else OWNER_SECRET,
            uses_pin=uses_pin,
        )
        Access.objects.create(user=user, business=business, role=role, can_use_kitchen=flag)
    # Tokens for the browser pass, written to the OS temp folder (never the repo), so the pass does not
    # spend the login rate limit. Only for these throwaway accounts.
    tokens = {}
    for suffix, *_rest in PEOPLE:
        refresh = RefreshToken.for_user(User.objects.get(mobile=PREFIX + suffix))
        tokens[suffix] = {"access": str(refresh.access_token), "refresh": str(refresh)}
    with open(os.path.join(tempfile.gettempdir(), "ek-step7-tokens.json"), "w", encoding="utf-8") as f:
        json.dump(tokens, f)
    print("seed: created Predeploy Cafe with 5 people")


if "--cleanup" in sys.argv:
    cleanup()
else:
    seed()
