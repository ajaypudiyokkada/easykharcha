"""R5 recipe grid: one call for the whole grid, and setting a missing price from it."""

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from businesses.models import Access, AccessRole
from stock.models import SellItem, SellItemIngredient, StockItem


class RecipeGridTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100009800", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Cafe", business_type="cafe")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"
        self.chicken = self.stock("Chicken", usual_price=Decimal("0.2"))
        self.paratha = self.stock("Paratha", unit="piece", unit_family="count")
        self.salt = self.stock("Salt", usual_price=Decimal("0.01"), is_consumable=True)

    def stock(self, name, unit="g", unit_family="weight", **extra):
        return StockItem.objects.create(
            business=self.business,
            name=name,
            unit=unit,
            unit_family=unit_family,
            created_by=self.owner,
            **extra,
        )

    def dish(self, name, *pairs, price="200"):
        dish = SellItem.objects.create(
            business=self.business,
            name=name,
            selling_price=Decimal(price),
            created_by=self.owner,
            group="Rolls",
        )
        for item, qty in pairs:
            SellItemIngredient.objects.create(
                sell_item=dish, stock_item=item, quantity=Decimal(qty)
            )
        return dish

    def grid(self):
        res = self.api.get(f"{self.base}recipes/grid/")
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def test_it_returns_dishes_cost_and_the_items_with_no_price(self):
        roll = self.dish(
            "Chicken roll", (self.chicken, "100"), (self.paratha, "1"), (self.salt, "2")
        )
        priced = self.dish("Plain", (self.chicken, "50"))
        data = self.grid()
        rows = {d["id"]: d for d in data["dishes"]}
        # The paratha has no price: the cost is unknown and names the missing item.
        self.assertIsNone(rows[roll.id]["cost"])
        self.assertEqual(rows[roll.id]["missing_prices"], ["Paratha"])
        self.assertEqual((rows[priced.id]["cost"], rows[priced.id]["cost_pct"]), ("10.00", 5))
        self.assertEqual(data["missing_price_items"], [self.paratha.id])
        self.assertTrue(data["can_edit_prices"])
        self.assertEqual(
            {i["id"] for i in data["stock"]}, {self.chicken.id, self.paratha.id, self.salt.id}
        )
        self.assertEqual(len(rows[roll.id]["lines"]), 3)

    def test_a_bought_item_and_an_inactive_dish_are_left_out(self):
        self.dish("Made", (self.chicken, "10"))
        bought = self.dish("Cola")
        SellItem.objects.filter(id=bought.id).update(item_kind="bought")
        gone = self.dish("Old")
        SellItem.objects.filter(id=gone.id).update(active=False)
        names = {d["name"] for d in self.grid()["dishes"]}
        self.assertEqual(names, {"Made"})

    def test_the_number_of_queries_does_not_grow_with_the_menu(self):
        self.dish("One", (self.chicken, "10"))
        with self.assertNumQueries(7):
            self.api.get(f"{self.base}recipes/grid/")
        for n in range(30):
            self.dish(f"Dish {n}", (self.chicken, "10"), (self.paratha, "1"))
        with self.assertNumQueries(7):
            self.api.get(f"{self.base}recipes/grid/")

    def test_setting_a_price_recalculates_every_dish_that_uses_the_item(self):
        a = self.dish("A", (self.paratha, "1"))
        b = self.dish("B", (self.paratha, "2"))
        res = self.api.patch(
            f"{self.base}stock-items/{self.paratha.id}/", {"usual_price": "12"}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.content)
        rows = {d["id"]: d for d in self.grid()["dishes"]}
        self.assertEqual((rows[a.id]["cost"], rows[b.id]["cost"]), ("12.00", "24.00"))
        self.assertEqual(self.grid()["missing_price_items"], [])

    def test_only_the_owner_sets_a_price_a_manager_and_a_helper_cannot(self):
        # The stock item sheet's rule: stockitems.manage (Owner only today) edits a price. The grid
        # follows it, so a Manager or Helper neither opens the grid nor changes a price.
        manager = User.objects.create_user(mobile="9100009801", name="M", password="x-Pass-1")
        helper = User.objects.create_user(mobile="9100009802", name="H", password="x-Pass-1")
        Access.objects.create(user=manager, business=self.business, role=AccessRole.MANAGER)
        Access.objects.create(user=helper, business=self.business, role=AccessRole.HELPER)
        url = f"{self.base}stock-items/{self.paratha.id}/"
        self.assertEqual(self.api.patch(url, {"usual_price": "9"}, format="json").status_code, 200)
        client = APIClient()
        for person in (manager, helper):
            client.force_authenticate(person)
            self.assertEqual(
                client.patch(url, {"usual_price": "1"}, format="json").status_code, 403
            )
            self.assertEqual(client.get(f"{self.base}recipes/grid/").status_code, 403)
        self.paratha.refresh_from_db()
        self.assertEqual(self.paratha.usual_price, Decimal("9"))
