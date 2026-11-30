"""Counts (numbers only, no personal data) how many EXISTING records would fail the shared phone and
email rules (backend/accounts/contact.py). Nothing is changed. Run: python scripts/count_invalid_contacts.py"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from accounts.contact import clean_email, clean_mobile  # noqa: E402
from accounts.models import User  # noqa: E402
from businesses.models import BusinessSettings  # noqa: E402
from invoices.models import Invoice  # noqa: E402


def report(label: str, total: int, bad: int) -> None:
    print(f"{label}: {bad} of {total} would fail")


users = User.objects.all()
report("user mobile", users.count(), sum(1 for u in users if clean_mobile(u.mobile) != u.mobile))
with_email = [u for u in users if u.email]
report("user email", len(with_email), sum(1 for u in with_email if clean_email(u.email) is None))
phones = list(Invoice.objects.exclude(customer_phone="").values_list("customer_phone", flat=True))
report(
    "invoice customer phone",
    len(phones),
    sum(1 for p in phones if clean_mobile(p) is None or not p.startswith("+91")),
)
report(
    "invoice customer name over 80 characters",
    Invoice.objects.exclude(customer_name="").count(),
    sum(1 for n in Invoice.objects.values_list("customer_name", flat=True) if len(n.strip()) > 80),
)
bill = list(BusinessSettings.objects.exclude(bill_phone="").values_list("bill_phone", flat=True))
report("bill settings phone", len(bill), sum(1 for p in bill if clean_mobile(p) is None))
