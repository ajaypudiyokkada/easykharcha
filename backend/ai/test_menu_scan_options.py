"""Menu scan review and EK setup: options expanded into dishes, AI recipes optional, and the
suggestion clean-up (names, tap water, oil, big protein amounts).
Run with: python manage.py test ai.test_menu_scan_options"""

from decimal import Decimal
from unittest import mock

from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import User
from ai.ek_setup import build_dish_input, build_owner_result, owner_family_name
from ai.ingredient_names import display_name, match_key
from ai.models import EkSetupRun, EkSetupRunStatus, MenuScan, MenuScanStatus
from ai.provider.base import AiCallResult
from ai.recipe_composer import compose_family_recipes
from businesses.creation import create_business
from stock.models import ItemKind, RecipeStatus, SellItem


def _dish(name, price=None, **extra):
    return {
        "name": name,
        "price": price,
        "confidence": 0.9,
        "kind": "dish",
        "note": "",
        "variants": [],
        **extra,
    }


class ScanBase(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100009100", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Scan Cafe", business_type="cafe")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"

    def scan(self, dishes, **extra):
        return MenuScan.objects.create(
            business=self.business,
            created_by=self.owner,
            status=MenuScanStatus.DONE,
            temp_dir="x",
            result={"is_menu": True, "sections": [{"name": "Starters", "dishes": dishes}]},
            **extra,
        )

    def review(self, scan):
        res = self.api.get(f"{self.base}ai/menu-scans/{scan.id}/")
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()


class ReviewOptionsTests(ScanBase):
    def rows(self, dishes):
        return self.review(self.scan(dishes))["sections"][0]["dishes"]

    def test_options_become_one_dish_each_with_their_own_price(self):
        rows = self.rows(
            [
                _dish(
                    "Chicken Wing",
                    variants=["4 pieces", "6 pieces", "12 pieces"],
                    variant_prices=[150, 210, 400],
                    variant_position="prefix",
                ),
                _dish("Fries", 99),
            ]
        )
        self.assertEqual(
            [(r["name"], r["price"]) for r in rows],
            [
                ("Chicken Wing 4 pieces", 150),
                ("Chicken Wing 6 pieces", 210),
                ("Chicken Wing 12 pieces", 400),
                ("Fries", 99),
            ],
        )
        # An expanded row is a plain dish now: it is not expanded a second time.
        self.assertTrue(all(r["variants"] == [] for r in rows[:3]))

    def test_a_suffix_heading_puts_the_option_first(self):
        rows = self.rows(
            [
                _dish(
                    "Manchurian",
                    variants=["Gobi", "Paneer"],
                    variant_prices=[120, 150],
                    variant_position="suffix",
                )
            ]
        )
        self.assertEqual([r["name"] for r in rows], ["Gobi Manchurian", "Paneer Manchurian"])

    def test_missing_prices_leave_the_rows_for_the_owner_to_fill(self):
        rows = self.rows([_dish("Momos", variants=["Veg", "Chicken"])])
        self.assertEqual(
            [(r["name"], r["price"]) for r in rows], [("Momos Veg", None), ("Momos Chicken", None)]
        )

    def test_each_row_is_checked_against_existing_dishes_by_its_own_name(self):
        SellItem.objects.create(
            business=self.business,
            name="Chicken Wing 6 pieces",
            selling_price=Decimal("1"),
            created_by=self.owner,
        )
        rows = self.rows(
            [_dish("Chicken Wing", variants=["4 pieces", "6 pieces"], variant_prices=[150, 210])]
        )
        self.assertEqual(
            [(r["name"], r["existing"]) for r in rows],
            [("Chicken Wing 4 pieces", False), ("Chicken Wing 6 pieces", True)],
        )


class AiRecipesChoiceTests(ScanBase):
    def test_off_by_default_and_the_choice_is_stored_on_the_scan(self):
        scan = self.scan([_dish("Tea", 20)])
        self.assertFalse(scan.ai_recipes)
        self.assertFalse(self.review(scan)["ai_recipes"])
        res = self.api.patch(
            f"{self.base}ai/menu-scans/{scan.id}/", {"ai_recipes": True}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.content)
        scan.refresh_from_db()
        self.assertTrue(scan.ai_recipes)
        self.api.patch(f"{self.base}ai/menu-scans/{scan.id}/", {"ai_recipes": False}, format="json")
        scan.refresh_from_db()
        self.assertFalse(scan.ai_recipes)

    def test_only_true_or_false_is_accepted(self):
        scan = self.scan([_dish("Tea", 20)])
        res = self.api.patch(
            f"{self.base}ai/menu-scans/{scan.id}/", {"ai_recipes": "yes"}, format="json"
        )
        self.assertEqual(res.status_code, 400)

    def test_with_it_off_the_dishes_are_saved_with_no_ai_call(self):
        """Switch off: Add N dishes only saves the dishes. Made-here ones say "Recipe needed", bought
        ones get their stock item, and no EK run or recipe call happens."""
        scan = self.scan([_dish("Veg Biryani", 220), _dish("Chocolate Brownie", 120)])
        self.api.patch(f"{self.base}ai/menu-scans/{scan.id}/", {"ai_recipes": False}, format="json")
        with (
            mock.patch("ai.jobs.suggest_setup", side_effect=AssertionError("no AI call")),
            mock.patch("ai.views.suggest_recipes", side_effect=AssertionError("no AI call")),
        ):
            res = self.api.post(
                f"{self.base}sell-items/bulk/",
                {
                    "items": [
                        {
                            "name": "Veg Biryani",
                            "selling_price": "220",
                            "group": "Mains",
                            "item_kind": "made",
                        },
                        {
                            "name": "Chocolate Brownie",
                            "selling_price": "120",
                            "group": "Desserts",
                            "item_kind": "bought",
                        },
                    ],
                    "skip_existing": True,
                },
                format="json",
            )
        self.assertEqual(res.status_code, 201, res.content)
        biryani = SellItem.objects.get(name="Veg Biryani")
        self.assertEqual(
            (biryani.item_kind, biryani.recipe_status), (ItemKind.MADE, RecipeStatus.NONE)
        )
        brownie = SellItem.objects.get(name="Chocolate Brownie")
        self.assertEqual(brownie.ingredients.get().stock_item.name, "Chocolate Brownie")
        self.assertFalse(EkSetupRun.objects.exists())


@override_settings(AI_FAKE=True)
class EkRunTests(ScanBase):
    def setUp(self):
        super().setUp()
        for name in ("Veg Biryani", "Paneer Roll", "Masala Chai"):
            SellItem.objects.create(
                business=self.business,
                name=name,
                selling_price=Decimal("100"),
                created_by=self.owner,
            )
        SellItem.objects.create(
            business=self.business,
            name="Brownie",
            selling_price=Decimal("100"),
            created_by=self.owner,
            item_kind=ItemKind.BOUGHT,
            recipe_status=RecipeStatus.CONFIRMED,
        )

    def test_with_it_on_the_ek_run_starts_for_the_scan_as_before(self):
        scan = self.scan([_dish("Veg Biryani", 220)])
        self.api.patch(f"{self.base}ai/menu-scans/{scan.id}/", {"ai_recipes": True}, format="json")
        res = self.api.post(f"{self.base}ai/menu-scans/{scan.id}/ek-setup/")
        self.assertIn(res.status_code, (200, 202), res.content)
        run = EkSetupRun.objects.get(menu_scan=scan)
        self.assertEqual(run.status, EkSetupRunStatus.DONE)
        covered = {d["name"] for d in run.result["best_sellers"]} | {
            m["name"] for f in run.result["families"] for m in f["members"]
        }
        self.assertNotIn("Brownie", covered)
        self.assertTrue(covered)

    def test_the_later_run_covers_only_the_dishes_that_were_picked(self):
        wanted = list(
            SellItem.objects.filter(
                business=self.business, name__in=["Paneer Roll", "Masala Chai"]
            ).values_list("id", flat=True)
        )
        brownie = SellItem.objects.get(name="Brownie").id
        res = self.api.post(
            f"{self.base}ai/ek-setup/for-dishes/", {"dish_ids": [*wanted, brownie]}, format="json"
        )
        self.assertEqual(res.status_code, 201, res.content)
        scan = MenuScan.objects.get(id=res.json()["scan_id"])
        self.assertTrue(scan.ai_recipes)
        dishes, ids = build_dish_input(self.business, scan)
        self.assertEqual(sorted(d["name"] for d in dishes), ["Masala Chai", "Paneer Roll"])
        self.assertEqual(sorted(ids.values()), sorted(wanted))
        # The run goes through the usual EK endpoints and only ever sees those dishes.
        run_res = self.api.post(f"{self.base}ai/menu-scans/{scan.id}/ek-setup/")
        self.assertIn(run_res.status_code, (200, 202), run_res.content)
        run = EkSetupRun.objects.get(menu_scan=scan)
        names = {m["name"] for f in run.result["families"] for m in f["members"]}
        self.assertTrue(names and names <= {"Masala Chai", "Paneer Roll"}, names)

    def test_picking_nothing_that_is_made_here_is_refused(self):
        brownie = SellItem.objects.get(name="Brownie").id
        res = self.api.post(
            f"{self.base}ai/ek-setup/for-dishes/", {"dish_ids": [brownie]}, format="json"
        )
        self.assertEqual(res.status_code, 400)
        res = self.api.post(f"{self.base}ai/ek-setup/for-dishes/", {"dish_ids": []}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_another_business_dishes_are_never_included(self):
        other_owner = User.objects.create_user(mobile="9100009101", name="P", password="x-Pass-1")
        other = create_business(user=other_owner, name="Other", business_type="cafe")
        theirs = SellItem.objects.create(
            business=other, name="Theirs", selling_price=Decimal("1"), created_by=other_owner
        )
        res = self.api.post(
            f"{self.base}ai/ek-setup/for-dishes/", {"dish_ids": [theirs.id]}, format="json"
        )
        self.assertEqual(res.status_code, 400)


class IngredientNameTests(SimpleTestCase):
    def test_common_kitchen_synonyms_are_one_item(self):
        groups = [
            ["cornflour", "Corn Flour", "corn starch", "Cornstarch"],
            ["ice", "Ice cubes", "ice cube"],
            ["black pepper", "Black Pepper Powder"],
            ["chilli powder", "Red chilli powder", "chili powder"],
            ["maida", "Flour", "All-purpose flour", "Refined flour (maida)"],
            ["bread crumbs", "Breadcrumbs"],
        ]
        for group in groups:
            self.assertEqual(len({match_key(name) for name in group}), 1, group)

    def test_wheat_flour_and_atta_stay_separate_from_maida(self):
        self.assertNotEqual(match_key("Wheat flour"), match_key("Maida"))
        self.assertNotEqual(match_key("Atta"), match_key("Maida"))
        self.assertNotEqual(match_key("Coffee powder"), match_key("Coffee"))

    def test_a_new_item_gets_the_plain_group_name(self):
        self.assertEqual(display_name("Cornflour"), "Corn flour")
        self.assertEqual(display_name("Breadcrumbs"), "Bread crumbs")


class FamilyNameTests(SimpleTestCase):
    def test_internal_keys_are_never_shown(self):
        self.assertEqual(
            owner_family_name("Chicken Roll family (rice_bread)"), "Chicken Roll family"
        )
        self.assertEqual(owner_family_name("Fried starters"), "Fried starters")
        self.assertEqual(owner_family_name("Rice (Basmati) dishes"), "Rice (Basmati) dishes")

    def test_two_families_that_lose_the_same_suffix_are_still_told_apart(self):
        raw = {
            "best_sellers": [],
            "bases": [],
            "ingredients": {"matched": [], "new": []},
            "families": [
                {
                    "name": f"Roll family ({kind})",
                    "type": kind,
                    "dishes": [],
                    "members": [],
                    "ingredients": [],
                    "minor_ingredients": [],
                    "bases_used": [],
                }
                for kind in ("snack", "rice_bread")
            ],
        }
        names = [f["name"] for f in build_owner_result(raw, {})["families"]]
        self.assertEqual(names, ["Roll family", "Roll family 2"])


def _reply(members, ingredients, minor=None):
    return AiCallResult(
        data={
            "portion_label": "1 plate",
            "members": members,
            "ingredients": ingredients,
            "minor_ingredients": minor or [],
        },
        model="test",
        input_tokens=1,
        output_tokens=1,
    )


def _line(name, amount, unit="g"):
    return {
        "name": name,
        "amount": amount,
        "unit": unit,
        "role": "auxiliary",
        "confidence": 0.8,
        "matched_stock_name": None,
    }


def _compose(dishes, reply):
    family = {"name": "Starters", "type": "snack", "dishes": dishes}
    out = compose_family_recipes(
        [family], [], "cafe", [], business=None, compose_fn=lambda *_a: reply
    )
    return out["families"][0]


class SuggestionCleanUpTests(TestCase):
    def test_tap_water_is_dropped_but_a_water_bottle_dish_keeps_its_bottled_water(self):
        reply = _reply(
            [
                {
                    "dish_name": "Lemon Tea",
                    "main_item_name": "Tea leaves",
                    "main_item_unit": "g",
                    "main_item_qty": 4,
                }
            ],
            [_line("Water", 150, "ml"), _line("Hot water", 100, "ml"), _line("Lemon", 20)],
            [_line("Bottled water", 1, "pieces")],
        )
        fam = _compose(["Lemon Tea"], reply)
        names = [i["name"] for i in fam["ingredients"] + fam["minor_ingredients"]]
        self.assertEqual(names, ["Lemon"])

        reply = _reply(
            [
                {
                    "dish_name": "Water bottle",
                    "main_item_name": "Bottled water",
                    "main_item_unit": "pieces",
                    "main_item_qty": 1,
                }
            ],
            [_line("Water", 100, "ml")],
        )
        fam = _compose(["Water bottle"], reply)
        self.assertEqual(fam["ingredients"], [])
        self.assertEqual(fam["members"][0]["main_item_name"], "Bottled water")

    def test_a_big_protein_amount_is_flagged_and_consumables_never_appear(self):
        reply = _reply(
            [
                {
                    "dish_name": "Chicken Wings",
                    "main_item_name": "Chicken",
                    "main_item_unit": "g",
                    "main_item_qty": 400,
                }
            ],
            [
                _line("Cooking oil", 300, "ml"),
                _line("Ginger garlic paste", 10),
                _line("Salt", 3),
                _line("Panko crumbs", 30),
            ],
            [_line("Black pepper", 2), _line("Garlic", 5)],
        )
        fam = _compose(["Chicken Wings"], reply)
        names = [i["name"] for i in fam["ingredients"]]
        self.assertEqual(names, ["Panko crumbs", "Garlic"])
        self.assertEqual(fam["minor_ingredients"], [])
        member = fam["members"][0]
        self.assertEqual((member["qty"], member["check_amount"]), (400.0, True))
        raw = {
            "best_sellers": [],
            "bases": [],
            "ingredients": {"matched": [], "new": []},
            "families": [{**fam, "name": "Starters"}],
        }
        shown = build_owner_result(raw, {})["families"][0]
        self.assertTrue(shown["members"][0]["check_amount"])

    def test_a_dish_has_at_most_three_main_items(self):
        reply = _reply(
            [
                {
                    "dish_name": "Chicken Roll",
                    "main_item_name": "Chicken",
                    "main_item_unit": "g",
                    "main_item_qty": 120,
                }
            ],
            [
                _line("Paratha", 1, "pieces"),
                _line("Onion", 30),
                _line("Cabbage", 20),
                _line("Egg", 1),
            ],
        )
        fam = _compose(["Chicken Roll"], reply)
        self.assertEqual(len(fam["ingredients"]), 2)  # plus the main item: three in all

    def test_a_normal_plate_is_left_alone(self):
        reply = _reply(
            [
                {
                    "dish_name": "Chicken Wings",
                    "main_item_name": "Chicken",
                    "main_item_unit": "g",
                    "main_item_qty": 200,
                }
            ],
            [_line("Panko crumbs", 30)],
        )
        fam = _compose(["Chicken Wings"], reply)
        self.assertFalse(fam["members"][0].get("check_amount"))
        self.assertEqual(fam["ingredients"][0]["amount"], 30)
        self.assertNotIn("check_amount", fam["ingredients"][0])
