"""Step F2: a menu item's short code and food type, and the Owner's category order.
Run with: python manage.py test stock.test_menu_fast_fields"""

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from stock.group_order import order_groups
from stock.models import SellItem, StockItem


class MenuFastFieldsTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100002000", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Fast Cafe", business_type="cafe")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"
        self.stock = StockItem.objects.create(
            business=self.business, name="Flour", unit="g", created_by=self.owner
        )

    def make(self, name, **extra):
        body = {
            "name": name,
            "selling_price": "50",
            "ingredients": [{"stock_item": self.stock.id, "quantity": "10"}],
            **extra,
        }
        return self.api.post(self.base + "sell-items/", body, format="json")

    def test_short_code_is_lowercased_and_unique_per_business(self):
        first = self.make("Chicken Bbq", short_code="CB", food_type="non_veg")
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(first.json()["short_code"], "cb")
        self.assertEqual(first.json()["food_type"], "non_veg")

        again = self.make("Cheese Burger", short_code="cb")
        self.assertEqual(again.status_code, 400)
        self.assertIn("Code 'cb' is already used by Chicken Bbq.", again.content.decode())

        # Blanks never clash, and another business may use the same code.
        self.assertEqual(self.make("Plain A").status_code, 201)
        self.assertEqual(self.make("Plain B").status_code, 201)
        other_owner = User.objects.create_user(mobile="9100002001", name="P", password="x-Pass-1")
        other = create_business(user=other_owner, name="Other", business_type="cafe")
        SellItem.objects.create(
            business=other,
            name="X",
            selling_price=Decimal("1"),
            short_code="cb",
            created_by=other_owner,
        )

    def test_edit_keeps_own_code_and_rejects_bad_codes(self):
        item = self.make("Tea", short_code="tea").json()
        url = self.base + f"sell-items/{item['id']}/"
        self.assertEqual(self.api.patch(url, {"short_code": "tea"}, format="json").status_code, 200)
        for bad in ("toolong7", "a-b", "a b"):
            res = self.api.patch(url, {"short_code": bad}, format="json")
            self.assertEqual(res.status_code, 400, bad)
        cleared = self.api.patch(url, {"short_code": "", "food_type": ""}, format="json")
        self.assertEqual(cleared.json()["short_code"], "")

    def test_existing_items_start_empty(self):
        item = SellItem.objects.create(
            business=self.business, name="Old", selling_price=Decimal("5"), created_by=self.owner
        )
        data = self.api.get(self.base + "sell-items/").json()
        row = next(r for r in data if r["id"] == item.id)
        self.assertEqual((row["short_code"], row["food_type"]), ("", ""))

    def test_category_order_with_unknown_groups(self):
        self.assertEqual(
            order_groups({"Drinks", "Mains", "Starters", "Zesty"}, ["starters", "Drinks", "Gone"]),
            ["Starters", "Drinks", "Mains", "Zesty"],
        )
        self.make("A", group="Mains")
        self.make("B", group="Drinks")
        self.make("C", group="Starters")
        url = self.base + "sell-items/group-order/"
        self.assertEqual(self.api.get(url).json()["order"], ["Drinks", "Mains", "Starters"])
        saved = self.api.put(url, {"order": ["Starters", "Drinks"]}, format="json")
        self.assertEqual(saved.json()["order"], ["Starters", "Drinks", "Mains"])
        # The order screen gets it with Popular.
        popular = self.api.get(self.base + "orders/popular/").json()
        self.assertEqual(popular["group_order"], ["Starters", "Drinks", "Mains"])

    def test_group_order_needs_menu_permission(self):
        outsider = User.objects.create_user(mobile="9100002002", name="Q", password="x-Pass-1")
        client = APIClient()
        client.force_authenticate(outsider)
        url = self.base + "sell-items/group-order/"
        self.assertEqual(client.get(url).status_code, 403)
        self.assertEqual(client.put(url, {"order": []}, format="json").status_code, 403)
