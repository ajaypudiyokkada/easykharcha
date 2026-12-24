"""Recipes made easy: kitchen consumables, best sellers first, and sizes from one dish.
Run with: python manage.py test stock.test_recipes_made_easy"""

from datetime import timedelta
from decimal import Decimal

from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from ai.models import EkSetupRun, EkSetupRunStatus, MenuScan
from businesses.creation import create_business
from counts.gap import gap_for_line
from purchases.models import Purchase, PurchaseLine
from reports.service import _sales_vs_cost
from sales.models import Sale
from stock import size_groups
from stock.consumables import guess_consumable
from stock.models import (
    ItemKind,
    RecipeStatus,
    SellItem,
    SellItemIngredient,
    SizeGroup,
    SizeGroupMember,
    StockItem,
)


class Base(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100009500", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Wings Co", business_type="cafe")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"

    def stock(self, name, unit="g", **extra):
        return StockItem.objects.create(
            business=self.business,
            name=name,
            unit=unit,
            unit_family={"piece": "count", "ml": "volume"}.get(unit, "weight"),
            created_by=self.owner,
            **extra,
        )

    def dish(self, name, price="100", **extra):
        return SellItem.objects.create(
            business=self.business,
            name=name,
            selling_price=Decimal(price),
            created_by=self.owner,
            **extra,
        )

    def give(self, dish, *pairs):
        for stock_item, qty in pairs:
            SellItemIngredient.objects.create(
                sell_item=dish, stock_item=stock_item, quantity=Decimal(qty)
            )

    def sell(self, dish, amount, days_ago=1, qty="1"):
        sale = Sale.objects.create(
            business=self.business,
            sell_item=dish,
            business_date=timezone.localdate() - timedelta(days=days_ago),
            quantity=Decimal(qty),
            amount=Decimal(amount),
            recorded_by=self.owner,
        )
        return sale

    def patch(self, dish, **body):
        return self.api.patch(f"{self.base}sell-items/{dish.id}/", body, format="json")


class ConsumableWordTests(SimpleTestCase):
    def test_cheap_kitchen_staples_are_guessed(self):
        for name in (
            "Salt",
            "Garam Masala",
            "Cooking oil",
            "Black pepper",
            "Chilli powder",
            "Turmeric powder",
            "Ghee",
            "Water",
            "Sugar",
            "Coriander",
            "Mint leaves",
            "Curry leaves",
            "Ginger garlic paste",
            "Oregano",
        ):
            self.assertTrue(guess_consumable(name), name)

    def test_a_finished_food_is_never_a_staple(self):
        for name in (
            "Cinnamon roll",
            "Masala Chai",
            "Pepper Chicken",
            "Garlic bread",
            "Masala tea",
            "Coffee shake",
            "Cinnamon cookies",
            "Mint brownie",
            "Pepper toast",
        ):
            self.assertFalse(guess_consumable(name), name)
        for name in ("Cinnamon", "Garam masala", "Black pepper", "Cooking oil", "Salt"):
            self.assertTrue(guess_consumable(name), name)

    def test_real_per_dish_costs_are_never_guessed(self):
        for name in (
            "Nacho Cheese Sauce",
            "Mayonnaise",
            "Honey Gochujang Sauce",
            "Creative Batter",
            "Tomato Ketchup",
            "Soy sauce",
            "Garlic dip",
            "Tandoori marinade",
            "Cheese slice",
            "Peri peri seasoning",
            "Creative Predust",
            "Bread breading",
            "Chocolate syrup",
            "Fresh cream",
            "Salted butter cream",
            "Chicken",
            "Paneer",
            "Maida",
            "Bell pepper",
            "Water bottle",
            "Mineral water",
            "Coffee powder",
        ):
            self.assertFalse(guess_consumable(name), name)


class MigrationTests(Base):
    """The data migration marks only the narrow list, and never an item a dish is built on."""

    def run_migration(self):
        import importlib

        from django.apps import apps

        module = importlib.import_module("stock.migrations.0020_mark_existing_consumables")
        module.mark_consumables(apps, None)

    def test_an_item_that_is_a_dishs_only_or_main_line_is_never_marked(self):
        oil, salt, chicken = (
            self.stock("Cooking oil", "ml"),
            self.stock("Salt"),
            self.stock("Chicken"),
        )
        sauce = self.stock("Nacho Cheese Sauce")
        StockItem.objects.update(is_consumable=False)
        fry = self.dish("Plain fry", recipe_status=RecipeStatus.CONFIRMED)
        self.give(fry, (oil, "30"))  # oil is its only line
        wings = self.dish("Wings", recipe_status=RecipeStatus.CONFIRMED)
        self.give(wings, (chicken, "200"), (salt, "3"))  # chicken is the main line
        dip = self.dish("Nachos", recipe_status=RecipeStatus.CONFIRMED)
        self.give(dip, (sauce, "40"))
        self.run_migration()
        flags = {i.name: i.is_consumable for i in StockItem.objects.filter(business=self.business)}
        self.assertEqual(
            flags,
            {"Cooking oil": False, "Salt": True, "Chicken": False, "Nacho Cheese Sauce": False},
        )
        for dish in (fry, wings, dip):
            dish.refresh_from_db()
            self.assertEqual(dish.recipe_status, RecipeStatus.CONFIRMED)

    def test_water_is_always_marked_and_oil_only_protected_when_it_is_the_only_line(self):
        water, oil, chicken = (
            self.stock("Water", "ml"),
            self.stock("Cooking oil", "ml"),
            self.stock("Chicken"),
        )
        sunflower = self.stock("Sunflower oil", "ml")
        StockItem.objects.update(is_consumable=False)
        # Water is the biggest line of this dish and oil the biggest of the next: both still marked.
        soup = self.dish("Soup", recipe_status=RecipeStatus.CONFIRMED)
        self.give(soup, (water, "300"), (chicken, "100"))
        fry = self.dish("Fry", recipe_status=RecipeStatus.CONFIRMED)
        self.give(fry, (oil, "150"), (chicken, "100"))
        # Oil that is a dish's only line stays a main item.
        plain = self.dish("Plain oil dish", recipe_status=RecipeStatus.CONFIRMED)
        self.give(plain, (sunflower, "20"))
        self.run_migration()
        flags = {i.name: i.is_consumable for i in StockItem.objects.filter(business=self.business)}
        self.assertEqual(
            flags,
            {"Water": True, "Cooking oil": True, "Chicken": False, "Sunflower oil": False},
        )

    def test_the_second_marking_step_fixes_a_database_that_ran_the_first_version(self):
        import importlib

        from django.apps import apps

        water = self.stock("Water", "ml")
        StockItem.objects.update(is_consumable=False)
        dish = self.dish("Tea", recipe_status=RecipeStatus.CONFIRMED)
        self.give(dish, (water, "100"))
        importlib.import_module("stock.migrations.0022_mark_consumables_again").mark_consumables(
            apps, None
        )
        water.refresh_from_db()
        dish.refresh_from_db()
        self.assertTrue(water.is_consumable)
        self.assertEqual(dish.recipe_status, RecipeStatus.NONE)  # only water: Recipe needed

    def test_a_dish_with_only_consumable_lines_goes_back_to_recipe_needed_and_the_report_says_so(
        self,
    ):
        from io import StringIO

        from django.core.management import call_command

        salt, turmeric, chicken = self.stock("Salt"), self.stock("Turmeric"), self.stock("Chicken")
        StockItem.objects.update(is_consumable=False)
        spice_mix = self.dish("Spice mix", recipe_status=RecipeStatus.CONFIRMED)
        self.give(spice_mix, (salt, "5"), (turmeric, "20"))  # turmeric is the biggest: protected
        other = self.dish("Salty", recipe_status=RecipeStatus.CONFIRMED)
        self.give(other, (salt, "9"), (chicken, "5"))  # salt is this dish's main line: protected
        self.run_migration()
        # Turmeric is protected by the spice mix and salt by the other dish, so nothing moves.
        self.assertEqual(StockItem.objects.filter(is_consumable=True).count(), 0)
        # Mark them by hand, then the report shows the dish that has no main item.
        StockItem.objects.filter(name__in=["Salt", "Turmeric"]).update(is_consumable=True)
        SellItem.objects.filter(id=spice_mix.id).update(recipe_status=RecipeStatus.NONE)
        out = StringIO()
        call_command("consumables_report", stdout=out)
        text = out.getvalue()
        self.assertIn("Wings Co", text)
        self.assertIn("moved back: Spice mix", text)


class ConsumableTests(Base):
    def test_a_new_item_is_marked_from_its_name_and_the_owner_can_change_it(self):
        salt, chicken = self.stock("Salt"), self.stock("Chicken")
        self.assertTrue(salt.is_consumable)
        self.assertFalse(chicken.is_consumable)
        res = self.api.post(
            f"{self.base}stock-items/bulk/",
            {"items": [{"name": "Garam masala", "unit": "g"}, {"name": "Paneer", "unit": "g"}]},
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        flags = {r["name"]: r["is_consumable"] for r in res.json()}
        self.assertEqual(flags, {"Garam masala": True, "Paneer": False})
        res = self.api.patch(
            f"{self.base}stock-items/{salt.id}/", {"is_consumable": False}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.content)
        salt.refresh_from_db()
        self.assertFalse(salt.is_consumable)

    def test_a_dish_is_set_up_with_one_main_item_and_never_by_consumables_alone(self):
        salt, oil, chicken = (
            self.stock("Salt"),
            self.stock("Cooking oil", "ml"),
            self.stock("Chicken"),
        )
        dish = self.dish("Fry")
        res = self.patch(
            dish,
            ingredients=[
                {"stock_item": salt.id, "quantity": "2"},
                {"stock_item": oil.id, "quantity": "10"},
            ],
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["recipe_status"], "none")  # still "Recipe needed"
        res = self.patch(
            dish,
            ingredients=[
                {"stock_item": salt.id, "quantity": "2"},
                {"stock_item": chicken.id, "quantity": "150"},
            ],
        )
        self.assertEqual(res.json()["recipe_status"], "confirmed")

    def test_consumables_are_left_out_of_dish_cost(self):
        chicken, salt = (
            self.stock("Chicken", usual_price=Decimal("0.5")),
            self.stock("Salt", usual_price=Decimal("0.2")),
        )
        dish = self.dish("Fry", recipe_status=RecipeStatus.CONFIRMED)
        self.give(dish, (chicken, "100"), (salt, "5"))
        self.sell(dish, "200")
        today = timezone.localdate()
        result = _sales_vs_cost(
            self.business, [(today - timedelta(days=3), today)], today - timedelta(days=3), today
        )
        self.assertEqual(Decimal(result["total"]["cost"]), Decimal("50"))  # 100 g x 0.5, no salt

    def test_a_consumable_is_never_compared_in_the_gap(self):
        salt = self.stock("Salt")
        row = gap_for_line(self.business, salt, Decimal("5"), None, None, Decimal("10"))
        self.assertEqual(
            (row["gap_status"], row["gap_reason"]), ("not_comparable", {"code": "consumable"})
        )
        self.assertFalse(row["flagged"])

    def test_the_report_has_a_kitchen_consumables_line(self):
        salt, chicken = self.stock("Salt"), self.stock("Chicken")
        dish = self.dish("Fry", recipe_status=RecipeStatus.CONFIRMED)
        self.give(dish, (chicken, "100"))
        self.sell(dish, "1000")
        purchase = Purchase.objects.create(
            business=self.business,
            purchase_date_time=timezone.now() - timedelta(days=1),
            total_amount=Decimal("0"),
            recorded_by=self.owner,
        )
        for item, total in ((salt, "60"), (chicken, "400")):
            PurchaseLine.objects.create(
                purchase=purchase,
                stock_item=item,
                quantity=Decimal("1"),
                unit_price=Decimal(total),
                line_total=Decimal(total),
            )
        res = self.api.get(f"{self.base}reports/summary/?period=7d")
        self.assertEqual(res.status_code, 200, res.content)
        line = res.json()["kitchen_consumables"]
        self.assertEqual(
            (Decimal(line["amount"]), Decimal(line["pct_of_sales"])), (Decimal("60"), Decimal("6"))
        )


class BestSellerTests(Base):
    def best(self):
        res = self.api.get(f"{self.base}recipes/best-sellers/")
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def test_top_ten_by_thirty_day_sales_with_shares(self):
        dishes = [self.dish(f"Dish {n}") for n in range(12)]
        for rank, dish in enumerate(dishes[:11]):
            self.sell(dish, str(1000 - rank * 50))
        self.sell(dishes[11], "99999", days_ago=45)  # older than 30 days: ignored
        data = self.best()
        self.assertEqual(data["basis"], "sales")
        self.assertEqual([d["name"] for d in data["dishes"]], [f"Dish {n}" for n in range(10)])
        self.assertEqual(data["total"], 10)
        self.assertEqual(data["others"], 2)
        first = data["dishes"][0]
        self.assertEqual(
            first["share_pct"], round(1000 / sum(1000 - r * 50 for r in range(11)) * 100)
        )
        self.assertGreater(data["top_share_pct"], 80)

    def test_bought_and_turned_off_dishes_are_not_listed(self):
        keep = self.dish("Biryani")
        self.sell(keep, "500")
        bought = self.dish("Coke", item_kind=ItemKind.BOUGHT)
        self.sell(bought, "900")
        gone = self.dish("Old special", active=False)
        self.sell(gone, "900")
        self.assertEqual([d["name"] for d in self.best()["dishes"]], ["Biryani"])

    def test_with_no_sales_the_scan_best_sellers_come_first_then_menu_order(self):
        dishes = [self.dish(f"Dish {n}") for n in range(5)]
        scan = MenuScan.objects.create(business=self.business, created_by=self.owner, temp_dir="x")
        EkSetupRun.objects.create(
            business=self.business,
            menu_scan=scan,
            status=EkSetupRunStatus.DONE,
            result={"best_sellers": [{"dish_id": dishes[3].id}, {"dish_id": dishes[1].id}]},
        )
        data = self.best()
        self.assertEqual(data["basis"], "best_seller")
        self.assertEqual(
            [d["name"] for d in data["dishes"]], ["Dish 3", "Dish 1", "Dish 0", "Dish 2", "Dish 4"]
        )
        self.assertTrue(all(d["share_pct"] is None for d in data["dishes"]))
        self.assertIsNone(data["top_share_pct"])

    def test_with_no_sales_and_no_scan_it_is_menu_order(self):
        for n in range(3):
            self.dish(f"Dish {n}")
        data = self.best()
        self.assertEqual(data["basis"], "menu")
        self.assertEqual([d["name"] for d in data["dishes"]], ["Dish 0", "Dish 1", "Dish 2"])

    def test_set_up_needs_a_main_item_and_the_card_flow_moves_on(self):
        chicken, salt = self.stock("Chicken"), self.stock("Salt")
        a, b, c = self.dish("A"), self.dish("B"), self.dish("C")
        for dish, amount in ((a, "300"), (b, "200"), (c, "100")):
            self.sell(dish, amount)
        self.give(b, (salt, "3"))  # consumables only: not set up
        data = self.best()
        self.assertEqual([d["set_up"] for d in data["dishes"]], [False, False, False])
        self.assertEqual((data["done"], data["next_dish_id"]), (0, a.id))
        # "Save & next": the card saves its main item and the list moves to the next dish.
        self.patch(a, ingredients=[{"stock_item": chicken.id, "quantity": "100"}])
        data = self.best()
        self.assertEqual((data["done"], data["next_dish_id"]), (1, b.id))
        # "Skip" saves nothing: B stays "Recipe needed" and C is next after B is skipped by the app.
        self.assertEqual(SellItem.objects.get(id=b.id).recipe_status, RecipeStatus.NONE)
        self.assertEqual(data["needs_recipe_total"], 2)
        # Setting up the rest finishes the top list.
        self.patch(b, ingredients=[{"stock_item": chicken.id, "quantity": "80"}])
        self.patch(c, ingredients=[{"stock_item": chicken.id, "quantity": "60"}])
        data = self.best()
        self.assertTrue(data["all_top_done"])
        self.assertIsNone(data["next_dish_id"])


class SizeDetectionTests(Base):
    def names(self, suggestions):
        return {s["name"]: [m["name"] for m in s["members"]] for s in suggestions}

    def test_numbers_become_sizes_with_the_number_as_the_factor(self):
        for name in ("Buffalo Wings 4 Wings", "Buffalo Wings 6 Wings", "Buffalo Wings 12 Wings"):
            self.dish(name)
        self.dish("Chicken 65")  # one size only: never a group
        found = size_groups.detect(self.business)
        self.assertEqual(len(found), 1)
        group = found[0]
        self.assertEqual((group["name"], group["unit_word"]), ("Buffalo Wings", "wing"))
        self.assertEqual(
            [(m["factor"], m["is_base"]) for m in group["members"]],
            [("4", True), ("6", False), ("12", False)],
        )

    def test_measures_are_sizes_too_but_not_inches(self):
        self.dish("Cola 250 ml")
        self.dish("Cola 500 ml")
        self.dish("Margherita 8 inch")
        self.dish("Margherita 12 inch")
        found = size_groups.detect(self.business)
        self.assertEqual(self.names(found), {"Cola": ["Cola 250 ml", "Cola 500 ml"]})
        self.assertEqual(found[0]["unit_word"], "")  # no "per ml" line

    def test_half_and_full_and_small_regular_large(self):
        self.dish("Chicken Biryani Half")
        self.dish("Chicken Biryani Full")
        for size in ("Small", "Regular", "Large"):
            self.dish(f"Latte {size}")
        found = {g["name"]: g for g in size_groups.detect(self.business)}
        biryani = {
            m["name"]: (m["factor"], m["is_base"]) for m in found["Chicken Biryani"]["members"]
        }
        self.assertEqual(
            biryani, {"Chicken Biryani Half": ("0.5", False), "Chicken Biryani Full": ("1", True)}
        )
        latte = {m["name"]: (m["factor"], m["is_base"]) for m in found["Latte"]["members"]}
        self.assertEqual(latte["Latte Small"], ("0.75", False))
        self.assertEqual(latte["Latte Regular"], ("1", True))
        self.assertEqual(latte["Latte Large"], ("1.25", False))

    def test_a_plain_name_next_to_a_size_word_is_the_regular_size(self):
        self.dish("Cafe Latte")
        self.dish("Cafe Latte Large")
        self.dish("Cold Coffee Mini")  # no plain dish next to it: not a group
        found = size_groups.detect(self.business)
        self.assertEqual(len(found), 1)
        members = {m["name"]: (m["factor"], m["is_base"]) for m in found[0]["members"]}
        self.assertEqual(members, {"Cafe Latte": ("1", True), "Cafe Latte Large": ("1.25", False)})
        self.assertEqual(found[0]["name"], "Cafe Latte")

    def test_mini_and_half_work_with_a_plain_name_too(self):
        self.dish("Biryani")
        self.dish("Biryani Half")
        self.dish("Brownie")
        self.dish("Brownie Mini")
        names = {
            g["name"]: {m["name"]: m["factor"] for m in g["members"]}
            for g in size_groups.detect(self.business)
        }
        self.assertEqual(names["Biryani"], {"Biryani": "1", "Biryani Half": "0.5"})
        self.assertEqual(names["Brownie"], {"Brownie": "1", "Brownie Mini": "0.5"})

    def test_already_linked_bought_and_other_business_dishes_are_left_out(self):
        a, b = self.dish("Nuggets 6 pcs"), self.dish("Nuggets 10 pcs")
        self.dish("Fanta 250 ml", item_kind=ItemKind.BOUGHT)
        self.dish("Fanta 500 ml", item_kind=ItemKind.BOUGHT)
        self.assertEqual(len(size_groups.detect(self.business)), 1)
        size_groups.create_group(
            self.business,
            "Nuggets",
            "piece",
            [
                {"sell_item": a.id, "factor": Decimal("6")},
                {"sell_item": b.id, "factor": Decimal("10")},
            ],
            a.id,
        )
        self.assertEqual(size_groups.detect(self.business), [])


class SizeRecipeTests(Base):
    def setUp(self):
        super().setUp()
        self.chicken, self.sauce = self.stock("Chicken"), self.stock("Wing sauce", "ml")
        self.sauce.is_consumable = False
        self.sauce.save(update_fields=["is_consumable"])
        self.sizes = {n: self.dish(f"Buffalo Wings {n} Wings") for n in (4, 6, 12)}

    def link(self):
        res = self.api.post(
            f"{self.base}sell-items/size-groups/",
            {
                "name": "Buffalo Wings",
                "unit_word": "wing",
                "base": self.sizes[4].id,
                "members": [
                    {"sell_item": d.id, "factor": str(n), "count": str(n)}
                    for n, d in self.sizes.items()
                ],
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        return res.json()["id"]

    def amounts(self):
        return {
            n: {i.stock_item.name: i.quantity for i in d.ingredients.select_related("stock_item")}
            for n, d in self.sizes.items()
        }

    def test_the_other_sizes_are_worked_out_from_the_one_the_owner_sets(self):
        gid = self.link()
        res = self.api.post(
            f"{self.base}sell-items/size-groups/{gid}/recipe/",
            {
                "base": [
                    {"stock_item": self.chicken.id, "quantity": "160"},
                    {"stock_item": self.sauce.id, "quantity": "20"},
                ]
            },
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        got = self.amounts()
        self.assertEqual(got[4]["Chicken"], Decimal("160"))
        self.assertEqual((got[6]["Chicken"], got[6]["Wing sauce"]), (Decimal("240"), Decimal("30")))
        self.assertEqual(
            (got[12]["Chicken"], got[12]["Wing sauce"]), (Decimal("480"), Decimal("60"))
        )
        for dish in self.sizes.values():
            dish.refresh_from_db()
            self.assertEqual(dish.recipe_status, RecipeStatus.CONFIRMED)
        body = res.json()
        # "= 40 g chicken and 5 ml sauce per wing"
        per_unit = {row["name"]: Decimal(row["quantity"]) for row in body["per_unit"]}
        self.assertEqual(per_unit, {"Chicken": Decimal("40"), "Wing sauce": Decimal("5")})
        self.assertFalse(any(m["is_manual"] for m in body["members"]))

    def test_changing_the_base_later_updates_the_automatic_sizes_but_not_a_manual_one(self):
        gid = self.link()
        self.api.post(
            f"{self.base}sell-items/size-groups/{gid}/recipe/",
            {
                "base": [{"stock_item": self.chicken.id, "quantity": "160"}],
                "members": [
                    {
                        "sell_item": self.sizes[6].id,
                        "ingredients": [{"stock_item": self.chicken.id, "quantity": "200"}],
                    }
                ],
            },
            format="json",
        )
        member = SizeGroupMember.objects.get(sell_item=self.sizes[6])
        self.assertTrue(member.is_manual)
        self.assertEqual(self.amounts()[6]["Chicken"], Decimal("200"))
        self.assertEqual(self.amounts()[12]["Chicken"], Decimal("480"))
        # The base is edited later in the normal recipe editor: 12 wings follows, 6 wings stays.
        res = self.patch(
            self.sizes[4], ingredients=[{"stock_item": self.chicken.id, "quantity": "200"}]
        )
        self.assertEqual(res.status_code, 200, res.content)
        got = self.amounts()
        self.assertEqual(got[12]["Chicken"], Decimal("600"))
        self.assertEqual(got[6]["Chicken"], Decimal("200"))

    def test_editing_an_automatic_size_by_hand_makes_it_manual(self):
        gid = self.link()
        self.api.post(
            f"{self.base}sell-items/size-groups/{gid}/recipe/",
            {"base": [{"stock_item": self.chicken.id, "quantity": "160"}]},
            format="json",
        )
        self.patch(self.sizes[12], ingredients=[{"stock_item": self.chicken.id, "quantity": "500"}])
        self.assertTrue(SizeGroupMember.objects.get(sell_item=self.sizes[12]).is_manual)
        self.patch(self.sizes[4], ingredients=[{"stock_item": self.chicken.id, "quantity": "100"}])
        got = self.amounts()
        self.assertEqual((got[6]["Chicken"], got[12]["Chicken"]), (Decimal("150"), Decimal("500")))

    def test_suggestions_and_unlinking(self):
        res = self.api.get(f"{self.base}sell-items/size-groups/")
        self.assertEqual(len(res.json()["suggestions"]), 1)
        self.assertEqual(res.json()["groups"], [])
        gid = self.link()
        res = self.api.get(f"{self.base}sell-items/size-groups/")
        self.assertEqual((len(res.json()["groups"]), res.json()["suggestions"]), (1, []))
        self.assertEqual(
            self.api.delete(f"{self.base}sell-items/size-groups/{gid}/").status_code, 204
        )
        self.assertFalse(SizeGroup.objects.exists())
        self.assertEqual(SellItem.objects.count(), 3)

    def test_a_group_needs_two_sizes_from_this_business_and_a_base(self):
        url = f"{self.base}sell-items/size-groups/"
        one = {
            "name": "X",
            "base": self.sizes[4].id,
            "members": [{"sell_item": self.sizes[4].id, "factor": "4"}],
        }
        self.assertEqual(self.api.post(url, one, format="json").status_code, 400)
        no_base = {
            "name": "X",
            "base": 999999,
            "members": [
                {"sell_item": self.sizes[4].id, "factor": "4"},
                {"sell_item": self.sizes[6].id, "factor": "6"},
            ],
        }
        self.assertEqual(self.api.post(url, no_base, format="json").status_code, 400)


class BulkRecipeTests(Base):
    def post(self, recipes):
        return self.api.post(
            f"{self.base}sell-items/recipes/bulk/", {"recipes": recipes}, format="json"
        )

    def lines(self, dish):
        return {
            i.stock_item.name: i.quantity for i in dish.ingredients.select_related("stock_item")
        }

    def test_it_saves_several_dishes_and_keeps_lines_the_grid_does_not_show(self):
        chicken, paneer, salt = self.stock("Chicken"), self.stock("Paneer"), self.stock("Salt")
        a, b = self.dish("Tikka"), self.dish("Roll")
        self.give(a, (chicken, "100"), (salt, "3"))
        res = self.post(
            [
                {"sell_item": a.id, "lines": [{"stock_item": paneer.id, "quantity": "150"}]},
                {"sell_item": b.id, "lines": [{"stock_item": chicken.id, "quantity": "80"}]},
            ]
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json(), {"saved": 2})
        # The main line was replaced; the consumable line it already had is kept as it was.
        self.assertEqual(self.lines(a), {"Paneer": Decimal("150"), "Salt": Decimal("3")})
        self.assertEqual(self.lines(b), {"Chicken": Decimal("80")})
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual((a.recipe_status, b.recipe_status), (RecipeStatus.CONFIRMED,) * 2)

    def test_it_is_all_or_nothing(self):
        chicken = self.stock("Chicken")
        other_owner = User.objects.create_user(mobile="9100009501", name="P", password="x-Pass-1")
        other = create_business(user=other_owner, name="Other", business_type="cafe")
        theirs = StockItem.objects.create(
            business=other, name="Theirs", unit="g", unit_family="weight", created_by=other_owner
        )
        a, b = self.dish("A"), self.dish("B")
        self.give(a, (chicken, "50"))
        res = self.post(
            [
                {"sell_item": a.id, "lines": [{"stock_item": chicken.id, "quantity": "999"}]},
                {"sell_item": b.id, "lines": [{"stock_item": theirs.id, "quantity": "10"}]},
            ]
        )
        self.assertEqual(res.status_code, 400, res.content)
        self.assertEqual(self.lines(a), {"Chicken": Decimal("50")})  # the first dish was not saved
        self.assertEqual(self.lines(b), {})

    def test_it_is_checked_like_the_single_editor(self):
        chicken = self.stock("Chicken")
        a = self.dish("A")
        twice = [
            {"stock_item": chicken.id, "quantity": "5"},
            {"stock_item": chicken.id, "quantity": "6"},
        ]
        for lines in (twice, [{"stock_item": chicken.id, "quantity": "0"}]):
            self.assertEqual(self.post([{"sell_item": a.id, "lines": lines}]).status_code, 400)
        self.assertEqual(self.post([]).status_code, 400)
        self.assertEqual(self.post([{"sell_item": 999999, "lines": []}]).status_code, 400)
        self.assertEqual(
            self.post(
                [{"sell_item": a.id, "lines": []}, {"sell_item": a.id, "lines": []}]
            ).status_code,
            400,
        )

    def test_a_base_size_updates_its_automatic_sizes_and_a_typed_size_becomes_manual(self):
        chicken = self.stock("Chicken")
        sizes = {n: self.dish(f"Hot Wings {n} Wings") for n in (4, 6, 12)}
        gid = self.api.post(
            f"{self.base}sell-items/size-groups/",
            {
                "name": "Hot Wings",
                "unit_word": "wing",
                "base": sizes[4].id,
                "members": [
                    {"sell_item": d.id, "factor": str(n), "count": str(n)} for n, d in sizes.items()
                ],
            },
            format="json",
        ).json()["id"]
        self.assertTrue(gid)

        def line(qty):
            return [{"stock_item": chicken.id, "quantity": qty}]

        self.post([{"sell_item": sizes[4].id, "lines": line("160")}])
        self.assertEqual(
            [self.lines(sizes[n])["Chicken"] for n in (6, 12)], [Decimal("240"), Decimal("480")]
        )
        # Typing into the 12-wing row (and changing the base in the same save): 12 stays as typed.
        self.post(
            [
                {"sell_item": sizes[4].id, "lines": line("200")},
                {"sell_item": sizes[12].id, "lines": line("500")},
            ]
        )
        self.assertTrue(SizeGroupMember.objects.get(sell_item=sizes[12]).is_manual)
        self.assertEqual(
            [self.lines(sizes[n])["Chicken"] for n in (6, 12)], [Decimal("300"), Decimal("500")]
        )
