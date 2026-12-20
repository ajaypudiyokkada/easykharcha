"""Barn fixes: a "shared" stock item ("Don't track per dish") can still be a dish ingredient and be
matched by name in the EK setup. Run with: python manage.py test stock.test_shared_items"""

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from ai.models import EkSetupRun, EkSetupRunStatus, MenuScan
from businesses.creation import create_business
from stock.models import SellItem, StockItem, Unit


class SharedItemTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100006000", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Barn", business_type="cafe")
        self.coffee = StockItem.objects.create(
            business=self.business,
            name="Coffee powder",
            unit=Unit.G,
            unit_family="weight",
            shared=True,
            created_by=self.owner,
        )
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"

    def test_shared_item_is_in_the_stock_list_and_a_valid_dish_ingredient(self):
        listed = self.api.get(self.base + "stock-items/").json()
        row = next(item for item in listed if item["name"] == "Coffee powder")
        self.assertTrue(row["shared"])
        made = self.api.post(
            self.base + "sell-items/",
            {
                "name": "Cold coffee",
                "selling_price": "120",
                "ingredients": [{"stock_item": self.coffee.id, "quantity": "10"}],
            },
            format="json",
        )
        self.assertEqual(made.status_code, 201, made.content)
        self.assertEqual(made.json()["ingredients"][0]["stock_item"], self.coffee.id)

    def test_ek_setup_matches_a_shared_item_by_name(self):
        scan = MenuScan.objects.create(business=self.business, created_by=self.owner)
        run = EkSetupRun.objects.create(
            business=self.business, menu_scan=scan, status=EkSetupRunStatus.DONE
        )
        dish = SellItem.objects.create(
            business=self.business, name="Latte", selling_price="150", created_by=self.owner
        )
        res = self.api.post(
            self.base + f"ai/menu-scans/{scan.id}/ek-setup/apply/",
            {
                "ingredients": [
                    {"key": "i1", "name": "coffee powder", "create": True, "unit_family": "g"}
                ],
                "bases": [],
                "recipes": [
                    {
                        "dish_id": dish.id,
                        "selected": True,
                        "main": {"ingredient_key": "i1", "qty": "8"},
                        "others": [],
                        "bases": [],
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["created_items"], 0)
        self.assertEqual(dish.ingredients.get().stock_item_id, self.coffee.id)
        self.assertEqual(StockItem.objects.filter(business=self.business).count(), 1)
        self.assertIsNotNone(run.id)
