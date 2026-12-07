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


class ShortCodeDuplicateTests(MenuFastFieldsTests):
    """The same rule from every way a code can be set: dish create, dish edit, quick-setup items."""

    def bulk(self, name):
        res = self.api.post(
            self.base + "sell-items/bulk/",
            {"items": [{"name": name, "selling_price": "10"}]},
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        return res.json()[0]

    def test_edit_cannot_take_a_code_another_dish_has(self):
        first = self.make("Alpha Curry", short_code="ac").json()
        second = self.make("Another Curry").json()
        res = self.api.patch(
            self.base + f"sell-items/{second['id']}/", {"short_code": "AC"}, format="json"
        )
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("Code 'ac' is already used by Alpha Curry.", res.content.decode())
        # The Short code field is named, so a form can show it under that field.
        self.assertEqual(
            res.json()["field_errors"]["short_code"], "Code 'ac' is already used by Alpha Curry."
        )
        # Nothing was saved, and the first item keeps its own code when edited.
        self.assertEqual(SellItem.objects.get(id=second["id"]).short_code, "")
        keep = self.api.patch(
            self.base + f"sell-items/{first['id']}/",
            {"short_code": "ac", "name": "Alpha Curry 2"},
            format="json",
        )
        self.assertEqual(keep.status_code, 200, keep.content)

    def test_duplicate_across_a_dish_and_a_quick_setup_item(self):
        self.make("Dish One", short_code="zz")
        plain = self.bulk("Plain Item")
        res = self.api.patch(
            self.base + f"sell-items/{plain['id']}/",
            {"short_code": "zz", "ingredients": [{"stock_item": self.stock.id, "quantity": "1"}]},
            format="json",
        )
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("already used by Dish One", res.content.decode())
        # And the other way round: a code held by a plain item blocks a new dish.
        SellItem.objects.filter(id=plain["id"]).update(short_code="qq")
        again = self.make("Dish Two", short_code="QQ")
        self.assertEqual(again.status_code, 400)
        self.assertIn("already used by Plain Item", again.content.decode())

    def test_the_database_itself_refuses_a_duplicate(self):
        from django.db import IntegrityError, transaction

        SellItem.objects.create(
            business=self.business,
            name="A",
            selling_price=Decimal("1"),
            short_code="db",
            created_by=self.owner,
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            SellItem.objects.create(
                business=self.business,
                name="B",
                selling_price=Decimal("1"),
                short_code="db",
                created_by=self.owner,
            )

    def test_same_code_in_two_businesses_is_allowed(self):
        self.assertEqual(self.make("Mine", short_code="ac").status_code, 201)
        other_owner = User.objects.create_user(mobile="9100002010", name="P", password="x-Pass-1")
        other = create_business(user=other_owner, name="Other Cafe", business_type="cafe")
        theirs = StockItem.objects.create(
            business=other, name="Rice", unit="g", created_by=other_owner
        )
        client = APIClient()
        client.force_authenticate(other_owner)
        res = client.post(
            f"/api/v1/businesses/{other.id}/sell-items/",
            {
                "name": "Theirs",
                "selling_price": "5",
                "short_code": "ac",
                "ingredients": [{"stock_item": theirs.id, "quantity": "1"}],
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)

    def test_an_item_without_a_recipe_can_get_a_code_without_one(self):
        plain = self.bulk("No Recipe Yet")
        res = self.api.patch(
            self.base + f"sell-items/{plain['id']}/", {"short_code": "nr"}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.content)
        item = SellItem.objects.get(id=plain["id"])
        self.assertEqual((item.short_code, item.recipe_status), ("nr", "none"))
