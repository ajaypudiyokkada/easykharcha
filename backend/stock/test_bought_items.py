"""Bought-in items (desserts etc.): switching a dish's kind, marking several at once, and the menu
scan's Made here / Bought choice.
Run with: python manage.py test stock.test_bought_items"""

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from ai.bought_hint import suggested_kind
from businesses.creation import create_business
from counts.gap import unit_cost_for
from counts.models import CountLine, CountLineState, CountType, StockCount
from purchases.models import Purchase, PurchaseLine
from reports.service import _sales_vs_cost
from sales.models import Sale
from stock.models import ItemKind, RecipeStatus, SellItem, SellItemIngredient, StockItem


class BoughtItemTestBase(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100007000", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Cafe", business_type="cafe")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"
        self.flour = StockItem.objects.create(
            business=self.business,
            name="Flour",
            unit="g",
            unit_family="weight",
            created_by=self.owner,
        )

    def dish(self, name="Brownie", *, with_recipe=False, price="120"):
        item = SellItem.objects.create(
            business=self.business,
            name=name,
            selling_price=Decimal(price),
            created_by=self.owner,
            recipe_status=RecipeStatus.CONFIRMED if with_recipe else RecipeStatus.NONE,
        )
        if with_recipe:
            SellItemIngredient.objects.create(
                sell_item=item, stock_item=self.flour, quantity=Decimal("80")
            )
        return item

    def patch(self, item, **body):
        return self.api.patch(f"{self.base}sell-items/{item.id}/", body, format="json")

    def stock(self, name):
        return StockItem.objects.filter(business=self.business, name__iexact=name).first()


class SwitchKindTests(BoughtItemTestBase):
    def test_made_to_bought_creates_a_piece_stock_item_and_a_one_to_one_line(self):
        item = self.dish()
        res = self.patch(item, item_kind="bought")
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertEqual((body["item_kind"], body["recipe_status"]), ("bought", "confirmed"))
        stock = self.stock("Brownie")
        self.assertEqual((stock.unit, stock.unit_family), ("piece", "count"))
        line = body["ingredients"][0]
        self.assertEqual((line["stock_item"], Decimal(line["quantity"])), (stock.id, Decimal("1")))

    def test_the_chosen_unit_is_used_for_a_new_stock_item(self):
        item = self.dish("Coke")
        res = self.patch(item, item_kind="bought", bought={"unit": "can"})
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self.stock("Coke").unit, "can")

    def test_a_same_name_stock_item_is_reused_whatever_its_case(self):
        existing = StockItem.objects.create(
            business=self.business,
            name="BROWNIE",
            unit="piece",
            unit_family="count",
            created_by=self.owner,
        )
        res = self.patch(self.dish("Brownie"), item_kind="bought")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["ingredients"][0]["stock_item"], existing.id)
        self.assertEqual(
            StockItem.objects.filter(business=self.business, name__iexact="brownie").count(), 1
        )

    def test_a_turned_off_same_name_stock_item_is_switched_back_on(self):
        existing = StockItem.objects.create(
            business=self.business,
            name="Brownie",
            unit="piece",
            unit_family="count",
            active=False,
            created_by=self.owner,
        )
        self.assertEqual(self.patch(self.dish(), item_kind="bought").status_code, 200)
        existing.refresh_from_db()
        self.assertTrue(existing.active)

    def test_another_business_stock_item_is_never_linked(self):
        other_owner = User.objects.create_user(mobile="9100007001", name="P", password="x-Pass-1")
        other = create_business(user=other_owner, name="Other", business_type="cafe")
        theirs = StockItem.objects.create(
            business=other,
            name="Brownie",
            unit="piece",
            unit_family="count",
            created_by=other_owner,
        )
        res = self.patch(self.dish(), item_kind="bought")
        self.assertNotEqual(res.json()["ingredients"][0]["stock_item"], theirs.id)

    def test_a_same_name_item_stocked_by_weight_is_refused_in_plain_words(self):
        StockItem.objects.create(
            business=self.business,
            name="Brownie",
            unit="g",
            unit_family="weight",
            created_by=self.owner,
        )
        item = self.dish()
        res = self.patch(item, item_kind="bought")
        self.assertEqual(res.status_code, 400)
        self.assertIn("can't be sold one at a time", res.content.decode())
        item.refresh_from_db()
        self.assertEqual(item.item_kind, ItemKind.MADE)

    def test_a_recipe_must_be_agreed_to_be_removed(self):
        item = self.dish("Cheesecake", with_recipe=True)
        res = self.patch(item, item_kind="bought")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "recipe_exists")
        item.refresh_from_db()
        self.assertEqual((item.item_kind, item.ingredients.count()), (ItemKind.MADE, 1))

        res = self.patch(item, item_kind="bought", remove_recipe=True)
        self.assertEqual(res.status_code, 200, res.content)
        lines = res.json()["ingredients"]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["stock_item_name"], "Cheesecake")

    def test_other_edits_in_the_same_save_still_apply(self):
        item = self.dish("Brownie")
        res = self.patch(item, item_kind="bought", name="Fudge brownie", selling_price="150")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["name"], "Fudge brownie")
        self.assertIsNotNone(self.stock("Fudge brownie"))

    def test_bought_to_made_keeps_the_stock_item_as_the_first_ingredient(self):
        item = self.dish()
        self.patch(item, item_kind="bought")
        stock = self.stock("Brownie")
        res = self.patch(item, item_kind="made")
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertEqual(body["item_kind"], "made")
        self.assertEqual([line["stock_item"] for line in body["ingredients"]], [stock.id])
        self.assertEqual(Decimal(body["ingredients"][0]["quantity"]), Decimal("1"))

    def test_bought_to_made_with_more_ingredients_replaces_the_recipe(self):
        item = self.dish()
        self.patch(item, item_kind="bought")
        stock = self.stock("Brownie")
        res = self.patch(
            item,
            item_kind="made",
            ingredients=[
                {"stock_item": stock.id, "quantity": "1"},
                {"stock_item": self.flour.id, "quantity": "30"},
            ],
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(len(res.json()["ingredients"]), 2)

    def test_an_item_with_past_sales_can_switch_both_ways(self):
        item = self.dish()
        Sale.objects.create(
            business=self.business,
            sell_item=item,
            business_date=timezone.localdate(),
            quantity=Decimal("2"),
            amount=Decimal("240"),
            recorded_by=self.owner,
        )
        self.assertEqual(self.patch(item, item_kind="bought").status_code, 200)
        self.assertEqual(self.patch(item, item_kind="made").status_code, 200)
        self.assertEqual(Sale.objects.filter(sell_item=item).count(), 1)

    def test_only_a_manager_of_sell_items_can_switch(self):
        helper = User.objects.create_user(mobile="9100007002", name="H", password="x-Pass-1")
        client = APIClient()
        client.force_authenticate(helper)
        item = self.dish()
        res = client.patch(
            f"{self.base}sell-items/{item.id}/", {"item_kind": "bought"}, format="json"
        )
        self.assertIn(res.status_code, (403, 404))


class MarkManyBoughtTests(BoughtItemTestBase):
    def mark(self, ids, **extra):
        return self.api.post(
            f"{self.base}sell-items/mark-bought/", {"ids": ids, **extra}, format="json"
        )

    def test_three_items_are_marked_in_one_go(self):
        items = [self.dish(name) for name in ("Brownie", "Cookie", "Cheesecake")]
        res = self.mark([i.id for i in items])
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertEqual(len(body["marked"]), 3)
        self.assertEqual(body["skipped"], [])
        for item in items:
            item.refresh_from_db()
            self.assertEqual(item.item_kind, ItemKind.BOUGHT)
            self.assertEqual(item.ingredients.count(), 1)
            self.assertEqual(item.ingredients.get().stock_item.name, item.name)

    def test_reuses_stock_and_skips_what_cannot_switch_while_the_rest_go_through(self):
        reused = StockItem.objects.create(
            business=self.business,
            name="cookie",
            unit="piece",
            unit_family="count",
            created_by=self.owner,
        )
        with_recipe = self.dish("Tart", with_recipe=True)
        cookie, brownie = self.dish("Cookie"), self.dish("Brownie")
        res = self.mark([with_recipe.id, cookie.id, brownie.id])
        body = res.json()
        self.assertEqual(sorted(i["name"] for i in body["marked"]), ["Brownie", "Cookie"])
        self.assertEqual([s["name"] for s in body["skipped"]], ["Tart"])
        self.assertEqual(cookie.ingredients.get().stock_item_id, reused.id)
        with_recipe.refresh_from_db()
        self.assertEqual(with_recipe.item_kind, ItemKind.MADE)

    def test_a_recipe_is_removed_when_the_owner_agreed(self):
        tart = self.dish("Tart", with_recipe=True)
        body = self.mark([tart.id], remove_recipe=True).json()
        self.assertEqual(len(body["marked"]), 1)
        tart.refresh_from_db()
        self.assertEqual(tart.item_kind, ItemKind.BOUGHT)

    def test_items_already_bought_are_left_alone_and_other_businesses_are_ignored(self):
        other_owner = User.objects.create_user(mobile="9100007003", name="P", password="x-Pass-1")
        other = create_business(user=other_owner, name="Other", business_type="cafe")
        theirs = SellItem.objects.create(
            business=other, name="Brownie", selling_price=Decimal("1"), created_by=other_owner
        )
        res = self.mark([theirs.id])
        self.assertEqual(res.json(), {"marked": [], "skipped": []})
        theirs.refresh_from_db()
        self.assertEqual(theirs.item_kind, ItemKind.MADE)


class BoughtItemStockAndCostTests(BoughtItemTestBase):
    def bought(self, name="Brownie"):
        item = self.dish(name)
        self.patch(item, item_kind="bought")
        item.refresh_from_db()
        return item, self.stock(name)

    def test_no_recipe_needed_for_bought_items(self):
        item, _ = self.bought()
        made = self.dish("Pasta")
        needing = SellItem.objects.filter(business=self.business).exclude(
            recipe_status=RecipeStatus.CONFIRMED
        )
        self.assertEqual([i.id for i in needing], [made.id])
        self.assertEqual(item.recipe_status, RecipeStatus.CONFIRMED)

    def test_a_sale_uses_one_unit_of_stock(self):
        item, stock = self.bought()
        yesterday = timezone.now() - timedelta(days=1)
        count = StockCount.objects.create(
            business=self.business,
            count_type=CountType.CLOSING,
            business_date=timezone.localdate() - timedelta(days=1),
            counted_by=self.owner,
            deadline_at=yesterday,
        )
        StockCount.objects.filter(id=count.id).update(submitted_at=yesterday)
        CountLine.objects.create(
            count=count, stock_item=stock, counted_qty=Decimal("12"), state=CountLineState.COUNTED
        )
        Sale.objects.create(
            business=self.business,
            sell_item=item,
            business_date=timezone.localdate(),
            quantity=Decimal("9"),
            amount=Decimal("1080"),
            recorded_by=self.owner,
        )
        rows = self.api.get(self.base + "stock-items/").json()
        row = next(r for r in rows if r["id"] == stock.id)
        self.assertEqual(Decimal(row["stock_on_hand"]), Decimal("3"))

    def test_cost_per_sale_is_the_last_purchase_price_else_the_usual_price(self):
        item, stock = self.bought()
        stock.usual_price = Decimal("40")
        stock.save(update_fields=["usual_price"])
        self.assertEqual(unit_cost_for(stock), Decimal("40"))
        purchase = Purchase.objects.create(
            business=self.business,
            purchase_date_time=timezone.now(),
            total_amount=Decimal("55"),
            recorded_by=self.owner,
        )
        PurchaseLine.objects.create(
            purchase=purchase,
            stock_item=stock,
            quantity=Decimal("1"),
            unit_price=Decimal("55"),
            line_total=Decimal("55"),
        )
        self.assertEqual(unit_cost_for(stock), Decimal("55"))

        Sale.objects.create(
            business=self.business,
            sell_item=item,
            business_date=timezone.localdate(),
            quantity=Decimal("2"),
            amount=Decimal("240"),
            recorded_by=self.owner,
        )
        today = timezone.localdate()
        result = _sales_vs_cost(self.business, [(today, today)], today, today)
        self.assertEqual(Decimal(str(result["total"]["cost"])), Decimal("110"))
        self.assertEqual(Decimal(str(result["coverage_pct"])), Decimal("100"))


class ScanReviewTests(BoughtItemTestBase):
    def bulk(self, items, **extra):
        return self.api.post(
            f"{self.base}sell-items/bulk/", {"items": items, **extra}, format="json"
        )

    def test_the_suggestion_marks_typical_ready_made_items(self):
        for name in (
            "Chocolate Brownie",
            "Coke",
            "Blueberry Cheesecake",
            "Bomboloni",
            "Oat cookies",
        ):
            self.assertEqual(suggested_kind(name), "bought", name)
        for name in ("Cold Coffee", "Veg Burger", "Lime Soda", "Cake Shake", "Fish and Chips"):
            self.assertEqual(suggested_kind(name), "made", name)

    def test_a_bought_row_creates_its_stock_item_and_needs_no_recipe(self):
        res = self.bulk(
            [
                {
                    "name": "Brownie",
                    "selling_price": "120",
                    "group": "Desserts",
                    "item_kind": "bought",
                },
                {"name": "Pasta", "selling_price": "220", "group": "Mains"},
            ]
        )
        self.assertEqual(res.status_code, 201, res.content)
        by_name = {row["name"]: row for row in res.json()}
        brownie, pasta = by_name["Brownie"], by_name["Pasta"]
        self.assertEqual((brownie["item_kind"], brownie["recipe_status"]), ("bought", "confirmed"))
        self.assertEqual(brownie["ingredients"][0]["stock_item"], self.stock("Brownie").id)
        self.assertEqual((pasta["item_kind"], pasta["recipe_status"]), ("made", "none"))

    def test_a_bought_row_reuses_a_same_name_stock_item(self):
        existing = StockItem.objects.create(
            business=self.business,
            name="Brownie",
            unit="piece",
            unit_family="count",
            created_by=self.owner,
        )
        res = self.bulk([{"name": "brownie", "selling_price": "1", "item_kind": "bought"}])
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()[0]["ingredients"][0]["stock_item"], existing.id)

    def test_a_bought_row_can_choose_its_unit(self):
        self.bulk([{"name": "Coke", "selling_price": "40", "item_kind": "bought", "unit": "can"}])
        self.assertEqual(self.stock("Coke").unit, "can")

    def test_a_weighed_same_name_stock_item_is_a_row_error_not_a_crash(self):
        StockItem.objects.create(
            business=self.business,
            name="Brownie",
            unit="g",
            unit_family="weight",
            created_by=self.owner,
        )
        res = self.bulk([{"name": "Brownie", "selling_price": "1", "item_kind": "bought"}])
        self.assertEqual(res.status_code, 422)
        self.assertEqual(res.json()["row_errors"][0]["row"], 1)
        self.assertFalse(SellItem.objects.filter(business=self.business, name="Brownie").exists())

    def test_kitchen_setup_does_not_ask_for_recipes_for_bought_items(self):
        from ai.ek_setup import build_dish_input

        self.dish("Pasta")
        brownie = self.dish("Brownie")
        self.patch(brownie, item_kind="bought")
        dishes, ids = build_dish_input(self.business)
        self.assertEqual([d["name"] for d in dishes], ["Pasta"])
        self.assertEqual(list(ids), ["pasta"])
