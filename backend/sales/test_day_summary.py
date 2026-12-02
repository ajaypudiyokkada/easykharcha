"""The Sales day summary behind both the Sales screen's Daily summary and Home's Sales card: one
total, counts of invoices and manual entries, and the unpaid part. Run with:
python manage.py test sales.test_day_summary"""

from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from stock.models import SellItem


class DaySummaryTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            mobile="9100000900", name="Owner", password="x-Pass-1"
        )
        self.business = create_business(user=self.owner, name="Day Cafe", business_type="cafe")
        self.item = SellItem.objects.create(
            business=self.business, name="Tea", selling_price=Decimal("100"), created_by=self.owner
        )
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"
        self.today = timezone.localdate().isoformat()

    def invoice(self, key, quantity, payment):
        body = {
            "sale_date": self.today,
            "lines": [{"sell_item": self.item.id, "quantity": quantity, "rate": "100"}],
            "idempotency_key": key,
        }
        if payment:
            body["payment"] = {"mode": "cash"}
        res = self.api.post(self.base + "invoices/", body, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        return res.json()

    def day(self):
        return self.api.get(self.base + f"sales/day/?date={self.today}").json()

    def test_total_counts_unpaid_and_voided(self):
        empty = self.day()["summary"]
        self.assertEqual(
            (Decimal(empty["sales_total"]), empty["invoices"], empty["manual_entries"]),
            (Decimal("0"), 0, 0),
        )

        self.invoice("a", "2", payment=True)  # 200 paid
        unpaid = self.invoice("b", "1", payment=False)  # 100 unpaid
        manual = self.api.post(
            self.base + "sales/",
            {
                "business_date": self.today,
                "lines": [{"sell_item": self.item.id, "quantity": "3", "amount": "300"}],
            },
            format="json",
        )
        self.assertEqual(manual.status_code, 201, manual.content)

        summary = self.day()["summary"]
        # Invoices and manual entries are both in the total (before tax).
        self.assertEqual(Decimal(summary["sales_total"]), Decimal("600"))
        self.assertEqual((summary["invoices"], summary["manual_entries"]), (2, 1))
        self.assertEqual(Decimal(summary["items_sold"]), Decimal("6"))
        self.assertEqual(Decimal(summary["unpaid_total"]), Decimal("100"))

        # A voided invoice leaves the total, the counts and the unpaid part.
        self.api.post(self.base + f"invoices/{unpaid['id']}/void/", {}, format="json")
        after = self.day()["summary"]
        self.assertEqual(Decimal(after["sales_total"]), Decimal("500"))
        self.assertEqual((after["invoices"], after["manual_entries"]), (1, 1))
        self.assertEqual(Decimal(after["unpaid_total"]), Decimal("0"))
