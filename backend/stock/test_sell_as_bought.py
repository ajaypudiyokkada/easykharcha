"""Setup UX step 1: "sell as bought" items and dishes saved without ingredients.
Run with: python manage.py test stock.test_sell_as_bought"""

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from stock.base_expansion import quantity_per_portion_by_sell_item
from stock.models import ItemKind, RecipeStatus, SellItem, StockItem


class SellAsBoughtTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100003000", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Cold Shop", business_type="cafe")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.url = f"/api/v1/businesses/{self.business.id}/sell-items/"

    def post(self, **extra):
        body = {"name": "Coke", "selling_price": "40", "item_kind": "bought", **extra}
        return self.api.post(self.url, body, format="json")

    def test_creates_item_and_linked_stock_item_with_one_to_one_line(self):
        res = self.post(
            group="Cold drinks",
            bought={"unit": "can", "pack_size_base_qty": "24", "usual_price": "32"},
        )
        self.assertEqual(res.status_code, 201, res.content)
        body = res.json()
        self.assertEqual(body["item_kind"], "bought")
        self.assertEqual(body["recipe_status"], "confirmed")
        stock = StockItem.objects.get(business=self.business, name="Coke")
        self.assertEqual((stock.unit, stock.unit_family), ("can", "count"))
        self.assertEqual(stock.pack_size_base_qty, Decimal("24"))
        self.assertEqual(stock.group, "Cold drinks")
        line = body["ingredients"][0]
        self.assertEqual(line["stock_item"], stock.id)
        self.assertEqual(Decimal(line["quantity"]), Decimal("1"))

    def test_links_to_an_existing_stock_item_instead_of_duplicating(self):
        stock = StockItem.objects.create(
            business=self.business, name="Coke", unit="can", created_by=self.owner
        )
        clash = self.post(bought={"unit": "can"})
        self.assertEqual(clash.status_code, 400)
        res = self.post(bought={"stock_item": stock.id})
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(StockItem.objects.filter(business=self.business).count(), 1)
        self.assertEqual(res.json()["ingredients"][0]["stock_item"], stock.id)

    def test_one_sold_uses_one_unit(self):
        res = self.post(bought={"unit": "piece"})
        item = SellItem.objects.get(id=res.json()["id"])
        stock = StockItem.objects.get(business=self.business, name="Coke")
        self.assertEqual(quantity_per_portion_by_sell_item(self.business, stock)[item], 1)
        self.assertEqual(item.recipe_status, RecipeStatus.CONFIRMED)

    def test_bought_needs_a_unit_or_a_stock_item(self):
        self.assertEqual(self.post().status_code, 400)
        self.assertEqual(self.post(bought={}).status_code, 400)

    def test_edit_keeps_kind_and_ignores_recipe_changes(self):
        res = self.post(bought={"unit": "can"})
        item_id = res.json()["id"]
        patched = self.api.patch(
            f"{self.url}{item_id}/", {"selling_price": "45", "ingredients": []}, format="json"
        )
        self.assertEqual(patched.status_code, 200, patched.content)
        self.assertEqual(patched.json()["item_kind"], "bought")
        self.assertEqual(len(patched.json()["ingredients"]), 1)

    def test_dish_can_be_saved_without_ingredients(self):
        res = self.api.post(self.url, {"name": "Biryani", "selling_price": "180"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()["item_kind"], ItemKind.MADE)
        self.assertEqual(res.json()["recipe_status"], "none")

    def test_clearing_a_dish_recipe_goes_back_to_recipe_needed(self):
        stock = StockItem.objects.create(
            business=self.business, name="Rice", unit="g", created_by=self.owner
        )
        made = self.api.post(
            self.url,
            {
                "name": "Biryani",
                "selling_price": "180",
                "ingredients": [{"stock_item": stock.id, "quantity": "200"}],
            },
            format="json",
        )
        self.assertEqual(made.json()["recipe_status"], "confirmed")
        cleared = self.api.patch(
            f"{self.url}{made.json()['id']}/", {"ingredients": []}, format="json"
        )
        self.assertEqual(cleared.status_code, 200, cleared.content)
        self.assertEqual(cleared.json()["recipe_status"], "none")
