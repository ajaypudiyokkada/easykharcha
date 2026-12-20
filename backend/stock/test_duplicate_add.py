"""Barn fixes: adding a stock item whose name already exists answers with a clear, per-field error
(the app shows it next to the Name box). Run with: python manage.py test stock.test_duplicate_add"""

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from stock.models import StockItem, Unit


class DuplicateStockItemAddTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100005000", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Barn", business_type="cafe")
        StockItem.objects.create(
            business=self.business,
            name="Coffee powder",
            unit=Unit.G,
            unit_family="weight",
            created_by=self.owner,
        )
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.url = f"/api/v1/businesses/{self.business.id}/stock-items/bulk/"

    def test_same_name_in_any_case_is_a_name_row_error(self):
        for typed in ("Coffee powder", "  coffee POWDER "):
            res = self.api.post(self.url, {"items": [{"name": typed, "unit": "g"}]}, format="json")
            self.assertEqual(res.status_code, 422, res.content)
            error = res.data["error"]
            self.assertEqual(error["code"], "BULK_VALIDATION_ERROR")
            rows = res.data["row_errors"]
            self.assertEqual(rows[0]["field"], "name")
            self.assertIn("already exists", rows[0]["message"])
        self.assertEqual(StockItem.objects.filter(business=self.business).count(), 1)
