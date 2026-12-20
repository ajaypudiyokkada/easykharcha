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


class TurnedOffItemTests(TestCase):
    """Barn fixes: a turned-off item still owns its name, so adding it again brings it back."""

    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100005001", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Barn", business_type="cafe")
        self.hidden = StockItem.objects.create(
            business=self.business,
            name="Coffee powder",
            unit=Unit.G,
            unit_family="weight",
            active=False,
            created_by=self.owner,
        )
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.url = f"/api/v1/businesses/{self.business.id}/stock-items/bulk/"

    def test_adding_a_turned_off_name_restores_it_with_201(self):
        res = self.api.post(
            self.url, {"items": [{"name": "coffee powder", "unit": "kg"}]}, format="json"
        )
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.data[0]["id"], self.hidden.id)
        self.assertTrue(res.data[0]["restored"])
        self.hidden.refresh_from_db()
        self.assertTrue(self.hidden.active)
        self.assertEqual(self.hidden.unit, Unit.G)  # keeps its own unit
        self.assertEqual(StockItem.objects.filter(business=self.business).count(), 1)

    def test_new_rows_are_not_marked_restored_and_order_is_kept(self):
        res = self.api.post(
            self.url,
            {"items": [{"name": "Sugar", "unit": "kg"}, {"name": "Coffee powder", "unit": "g"}]},
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual([row["name"] for row in res.data], ["Sugar", "Coffee powder"])
        self.assertEqual([row["restored"] for row in res.data], [False, True])

    def test_a_different_kind_of_unit_is_not_changed_silently(self):
        res = self.api.post(
            self.url, {"items": [{"name": "Coffee powder", "unit": "piece"}]}, format="json"
        )
        self.assertEqual(res.status_code, 422, res.content)
        row = res.data["row_errors"][0]
        self.assertEqual(row["code"], "hidden_unit_mismatch")
        self.assertEqual(row["existing_item_id"], self.hidden.id)
        self.assertIn("An old Coffee powder exists", row["message"])
        self.hidden.refresh_from_db()
        self.assertFalse(self.hidden.active)

    def test_an_active_duplicate_still_fails(self):
        self.hidden.active = True
        self.hidden.save(update_fields=["active"])
        res = self.api.post(
            self.url, {"items": [{"name": "Coffee powder", "unit": "g"}]}, format="json"
        )
        self.assertEqual(res.status_code, 422, res.content)


class LooseCountItemTests(TestCase):
    """Bought in "Loose (pieces)": no pack size, so a purchase is entered straight in pieces."""

    def test_loose_count_item_and_a_purchase_of_40_pieces(self):
        from decimal import Decimal

        from purchases.models import PurchaseLine

        owner = User.objects.create_user(mobile="9100005002", name="O", password="x-Pass-1")
        business = create_business(user=owner, name="Barn", business_type="cafe")
        api = APIClient()
        api.force_authenticate(owner)
        base = f"/api/v1/businesses/{business.id}/"
        res = api.post(
            base + "stock-items/bulk/",
            {"items": [{"name": "Pav", "unit": "piece"}]},
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        self.assertIsNone(res.data[0]["pack_size_base_qty"])
        item = StockItem.objects.get(business=business, name="Pav")
        bought = api.post(
            base + "purchases/",
            {
                "supplier_name": "",
                "purchase_date_time": "2026-12-20T10:00:00Z",
                "note": "",
                "lines": [
                    {
                        "stock_item": item.id,
                        "quantity": "40",
                        "unit_price": "5",
                        "line_total": "200.00",
                        "entry_unit": "piece",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(bought.status_code, 201, bought.content)
        self.assertEqual(PurchaseLine.objects.get(stock_item=item).quantity, Decimal("40"))
