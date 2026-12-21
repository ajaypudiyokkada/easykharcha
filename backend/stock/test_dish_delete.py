"""Deleting a dish that was never sold, and turned-off dishes not owning a name."""

from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from ai.ek_setup import build_dish_input
from businesses.creation import create_business
from sales.models import Sale
from stock.models import SellItem, SellItemIngredient, StockItem, Unit


class DishDeleteTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100006100", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Cafe", business_type="restaurant")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/sell-items"
        self.flour = StockItem.objects.create(
            business=self.business,
            name="Flour",
            unit=Unit.G,
            unit_family="weight",
            created_by=self.owner,
        )

    def dish(self, name, active=True, short_code=""):
        return SellItem.objects.create(
            business=self.business,
            name=name,
            selling_price=Decimal("50"),
            active=active,
            short_code=short_code,
            created_by=self.owner,
        )

    def sell(self, dish):
        Sale.objects.create(
            business=self.business,
            sell_item=dish,
            business_date=timezone.localdate(),
            quantity=Decimal("1"),
            amount=Decimal("50"),
            recorded_by=self.owner,
        )

    # --- delete ---------------------------------------------------------------------------------

    def test_a_dish_never_sold_is_deleted_with_its_recipe_lines(self):
        dish = self.dish("Naan", active=False)
        SellItemIngredient.objects.create(
            sell_item=dish, stock_item=self.flour, quantity=Decimal("100")
        )
        response = self.api.delete(f"{self.base}/{dish.id}/")
        self.assertEqual(response.status_code, 204, response.content)
        self.assertFalse(SellItem.objects.filter(id=dish.id).exists())
        self.assertFalse(SellItemIngredient.objects.filter(stock_item=self.flour).exists())
        self.assertTrue(StockItem.objects.filter(id=self.flour.id).exists())  # the ingredient stays

    def test_a_dish_with_sales_is_refused_and_kept(self):
        dish = self.dish("Naan", active=False)
        self.sell(dish)
        response = self.api.delete(f"{self.base}/{dish.id}/")
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(
            response.json()["error"]["message"],
            "This dish has sales, so it can only be turned off.",
        )
        self.assertTrue(SellItem.objects.filter(id=dish.id).exists())

    def test_someone_else_cannot_delete_it(self):
        dish = self.dish("Naan", active=False)
        stranger = User.objects.create_user(mobile="9100006101", name="S", password="x-Pass-1")
        other = APIClient()
        other.force_authenticate(stranger)
        response = other.delete(f"{self.base}/{dish.id}/")
        self.assertIn(response.status_code, (403, 404))
        self.assertTrue(SellItem.objects.filter(id=dish.id).exists())

    def test_delete_all_unused_inactive_keeps_sold_and_active_dishes(self):
        gone_a, gone_b = self.dish("A", active=False), self.dish("B", active=False)
        sold = self.dish("Sold", active=False)
        self.sell(sold)
        live = self.dish("Live")
        response = self.api.post(f"{self.base}/delete-unused/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {"deleted": 2})
        self.assertEqual(set(SellItem.objects.values_list("id", flat=True)), {sold.id, live.id})
        self.assertFalse(SellItem.objects.filter(id__in=[gone_a.id, gone_b.id]).exists())

    def test_the_list_says_which_inactive_dishes_can_be_deleted(self):
        unsold, sold = self.dish("Unsold", active=False), self.dish("Sold", active=False)
        self.sell(sold)
        rows = {r["id"]: r for r in self.api.get(f"{self.base}/?include_inactive=1").json()}
        self.assertTrue(rows[unsold.id]["can_delete"])
        self.assertFalse(rows[sold.id]["can_delete"])

    # --- a turned-off dish does not own its name ----------------------------------------------------

    def test_a_new_dish_can_reuse_an_inactive_dishs_name_and_short_code(self):
        self.dish("Wings", active=False, short_code="wg")
        created = self.api.post(
            f"{self.base}/bulk/",
            {"items": [{"name": "wings", "selling_price": "99"}]},
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.content)
        self.assertEqual(SellItem.objects.filter(name__iexact="wings", active=True).count(), 1)

    def test_renaming_an_active_dish_to_an_inactive_ones_name_works(self):
        self.dish("Wings", active=False)
        other = self.dish("Rolls")
        response = self.api.patch(f"{self.base}/{other.id}/", {"name": "Wings"}, format="json")
        self.assertEqual(response.status_code, 200, response.content)

    def test_turning_a_dish_back_on_is_refused_when_an_active_one_has_its_name(self):
        old = self.dish("Wings", active=False)
        self.dish("Wings")
        response = self.api.patch(f"{self.base}/{old.id}/", {"active": True}, format="json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("active dish already has this name", response.json()["error"]["message"])
        old.refresh_from_db()
        self.assertFalse(old.active)

    def test_two_active_dishes_still_cannot_share_a_name(self):
        self.dish("Wings")
        response = self.api.post(
            f"{self.base}/bulk/",
            {"items": [{"name": "WINGS", "selling_price": "9"}]},
            format="json",
        )
        self.assertEqual(response.status_code, 422, response.content)

    # --- kitchen setup ---------------------------------------------------------------------------------

    def test_kitchen_setup_never_lists_an_inactive_dish(self):
        self.dish("Live dish")
        self.dish("Buffalo Wings 6 Wings", active=False)
        dishes, ids = build_dish_input(self.business)
        self.assertEqual([d["name"] for d in dishes], ["Live dish"])
        self.assertEqual(len(ids), 1)
