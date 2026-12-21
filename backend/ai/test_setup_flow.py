"""Setup flow fixes 6-8: the EK run's stage, the stock group guess, and the recipe prompt rule."""

from django.test import SimpleTestCase, TestCase

from ai.ek_apply import guess_stock_group
from ai.models import EkSetupRun, EkSetupRunStatus
from ai.prompts import FAMILY_RECIPE_PROMPT_VERSION, FAMILY_RECIPE_SYSTEM_PROMPT
from ai.views import _ek_setup_payload


class StockGroupGuessTests(SimpleTestCase):
    def test_common_menu_ingredients_get_a_real_group(self):
        cases = {
            "Potato": "Vegetables",
            "Milk": "Dairy",
            "Chicken Breast": "Meat & eggs",
            "Burger Bun": "Bakery",
            "Tomato Ketchup": "Sauces",
            "Cold Coffee Powder": "Beverages",
            "Sunflower Oil": "Groceries & dry goods",
            "Takeaway Box": "Packaging",
        }
        for name, group in cases.items():
            self.assertEqual(guess_stock_group(name), group, name)

    def test_unknown_name_is_other_never_blank(self):
        self.assertEqual(guess_stock_group("Zzyzx"), "Other")
        self.assertEqual(guess_stock_group(""), "Other")

    def test_whole_words_only(self):
        # "cabbage" must not match "bag" (Packaging), "buttermilk" is not "butter" by substring.
        self.assertEqual(guess_stock_group("Cabbage"), "Vegetables")


class EkRunStageTests(TestCase):
    def _run(self, status, stage):
        run = EkSetupRun(id=1, status=status, stage=stage)
        return _ek_setup_payload(run)

    def test_running_payload_carries_the_stage(self):
        data = self._run(EkSetupRunStatus.RUNNING, "recipes")
        self.assertEqual(data["stage"], "recipes")

    def test_failed_payload_has_no_stage(self):
        self.assertNotIn("stage", self._run(EkSetupRunStatus.FAILED, "recipes"))


class FamilyPromptTests(SimpleTestCase):
    def test_prompt_demands_main_items_for_common_dishes(self):
        self.assertGreaterEqual(FAMILY_RECIPE_PROMPT_VERSION, 3)
        text = FAMILY_RECIPE_SYSTEM_PROMPT
        self.assertIn("Potato for any fries", text)
        self.assertIn("Milk for a cold coffee", text)
        self.assertNotIn("return empty lists rather than guessing", text)


class EkApplyDuplicateNameTests(TestCase):
    """Barn fixes: a "new" ingredient whose name already exists links instead of clashing."""

    def setUp(self):
        from rest_framework.test import APIClient

        from accounts.models import User
        from ai.models import MenuScan
        from businesses.creation import create_business
        from stock.models import SellItem, StockItem, Unit

        self.owner = User.objects.create_user(mobile="9100004000", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Barn", business_type="cafe")
        self.milk = StockItem.objects.create(
            business=self.business,
            name="Milk",
            unit=Unit.ML,
            unit_family="volume",
            created_by=self.owner,
        )
        self.scan = MenuScan.objects.create(business=self.business, created_by=self.owner)
        self.run = EkSetupRun.objects.create(
            business=self.business, menu_scan=self.scan, status=EkSetupRunStatus.DONE
        )
        self.dish = SellItem.objects.create(
            business=self.business,
            name="Cold coffee",
            selling_price="120",
            created_by=self.owner,
        )
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.url = (
            f"/api/v1/businesses/{self.business.id}/ai/menu-scans/{self.scan.id}/ek-setup/apply/"
        )

    def payload(self, ingredient_name="  milk "):
        return {
            "ingredients": [
                {"key": "i1", "name": ingredient_name, "create": True, "unit_family": "ml"}
            ],
            "bases": [],
            "recipes": [
                {
                    "dish_id": self.dish.id,
                    "selected": True,
                    "main": {"ingredient_key": "i1", "qty": "200"},
                    "others": [],
                    "bases": [],
                }
            ],
        }

    def test_new_ingredient_with_an_existing_name_links_to_it(self):
        from stock.models import StockItem

        res = self.api.post(self.url, self.payload(), format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["created_items"], 0)
        self.assertEqual(res.data["linked_items"], 1)
        self.assertEqual(res.data["recipes_applied"], 1)
        self.assertEqual(StockItem.objects.filter(business=self.business).count(), 1)
        self.assertEqual(self.dish.ingredients.get().stock_item_id, self.milk.id)

    def test_retry_creates_no_duplicates(self):
        from stock.models import StockItem

        body = self.payload("Hazelnut syrup")
        first = self.api.post(self.url, body, format="json")
        second = self.api.post(self.url, body, format="json")
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(second.status_code, 200, second.content)
        self.assertEqual(first.data["created_items"], 1)
        self.assertEqual(second.data["created_items"], 0)
        self.assertEqual(StockItem.objects.filter(name="Hazelnut syrup").count(), 1)

    def test_one_bad_dish_is_skipped_not_fatal(self):
        from stock.models import SellItem

        other = SellItem.objects.create(
            business=self.business, name="Latte", selling_price="150", created_by=self.owner
        )
        body = self.payload()
        body["recipes"].append(
            {
                "dish_id": other.id,
                "selected": True,
                "main": {"ingredient_key": "i1", "qty": "not-a-number"},
                "others": [],
                "bases": [],
            }
        )
        res = self.api.post(self.url, body, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["recipes_applied"], 1)
        self.assertIn(
            {"type": "recipe", "dish_id": other.id, "name": "Latte", "reason": "error"},
            res.data["skipped"],
        )


class EkApplyTurnedOffItemTests(EkApplyDuplicateNameTests):
    """Barn fixes: a turned-off item with the same name is linked and switched back on."""

    def test_turned_off_item_is_restored_and_linked(self):
        from stock.models import StockItem

        self.milk.active = False
        self.milk.save(update_fields=["active"])
        res = self.api.post(self.url, self.payload(), format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["created_items"], 0)
        self.assertEqual(res.data["restored_items"], ["Milk"])
        self.milk.refresh_from_db()
        self.assertTrue(self.milk.active)
        self.assertEqual(StockItem.objects.filter(business=self.business).count(), 1)
        self.assertEqual(self.dish.ingredients.get().stock_item_id, self.milk.id)


class EkApplyMixedIngredientsTests(EkApplyDuplicateNameTests):
    """Regression: new ingredients are created next to existing ones, and a dish with no main item
    keeps its other lines."""

    def test_new_and_existing_ingredients_in_one_dish(self):
        from stock.models import StockItem

        body = {
            "ingredients": [
                {
                    "key": "milk",
                    "name": "Milk",
                    "create": False,
                    "existing_item_id": self.milk.id,
                    "unit_family": "ml",
                },
                {"key": "ice", "name": "Ice cubes", "create": True, "unit_family": "g"},
                {
                    "key": "vic",
                    "name": "Vanilla ice cream",
                    "create": True,
                    "unit_family": "pieces",
                },
            ],
            "bases": [],
            "recipes": [
                {
                    "dish_id": self.dish.id,
                    "selected": True,
                    "main": {"ingredient_key": "milk", "qty": "200"},
                    "others": [
                        {"ingredient_key": "ice", "qty": "50"},
                        {"ingredient_key": "vic", "qty": "2"},
                    ],
                    "bases": [],
                }
            ],
        }
        res = self.api.post(self.url, body, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["created_items"], 2)
        self.assertEqual(self.dish.ingredients.count(), 3)
        self.assertTrue(StockItem.objects.filter(name="Ice cubes").exists())
        self.assertTrue(StockItem.objects.filter(name="Vanilla ice cream").exists())

    def test_dish_with_no_main_item_keeps_its_other_lines(self):
        body = {
            "ingredients": [
                {"key": "tea", "name": "Tea leaves", "create": True, "unit_family": "g"},
                {
                    "key": "milk",
                    "name": "Milk",
                    "create": False,
                    "existing_item_id": self.milk.id,
                    "unit_family": "ml",
                },
            ],
            "bases": [],
            "recipes": [
                {
                    "dish_id": self.dish.id,
                    "selected": True,
                    "others": [
                        {"ingredient_key": "tea", "qty": "3"},
                        {"ingredient_key": "milk", "qty": "100"},
                    ],
                    "bases": [],
                }
            ],
        }
        res = self.api.post(self.url, body, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["recipes_applied"], 1)
        self.assertEqual(self.dish.ingredients.count(), 2)


class EkApplyDuplicateLineTests(EkApplyDuplicateNameTests):
    """A repeated ingredient is merged and a blank line dropped — never a lost dish."""

    def _body(self, main_qty, others):
        return {
            "ingredients": [
                {
                    "key": "milk",
                    "name": "Milk",
                    "create": False,
                    "existing_item_id": self.milk.id,
                    "unit_family": "ml",
                },
                {"key": "ice", "name": "Ice", "create": True, "unit_family": "g"},
            ],
            "bases": [],
            "recipes": [
                {
                    "dish_id": self.dish.id,
                    "selected": True,
                    "main": {"ingredient_key": "milk", "qty": main_qty},
                    "others": others,
                    "bases": [],
                }
            ],
        }

    def test_duplicate_main_and_other_merge_and_save(self):
        body = self._body("200", [{"ingredient_key": "milk", "qty": "50"}])
        res = self.api.post(self.url, body, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["recipes_applied"], 1)
        line = self.dish.ingredients.get()
        self.assertEqual(line.stock_item_id, self.milk.id)
        self.assertEqual(line.quantity, 250)

    def test_blank_line_is_dropped_but_the_dish_saves(self):
        body = self._body("200", [{"ingredient_key": "ice", "qty": ""}])
        res = self.api.post(self.url, body, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["recipes_applied"], 1)
        self.assertEqual(self.dish.ingredients.count(), 1)

    def test_dish_with_only_blank_lines_says_which_have_no_amount(self):
        body = self._body("0", [{"ingredient_key": "ice", "qty": ""}])
        res = self.api.post(self.url, body, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["recipes_applied"], 0)
        entry = res.data["skipped"][0]
        self.assertEqual(entry["reason"], "no_amount")
        self.assertEqual(entry["name"], "Latte" if False else self.dish.name)
        self.assertEqual(entry["items"], ["Ice", "Milk"])


class EkApplyCleanNamesTests(EkApplyDuplicateNameTests):
    """Ingredient names are plain, alias names link to what the business already has, and the prep
    note goes on the recipe line."""

    def test_alias_name_links_to_an_existing_item(self):
        from stock.models import StockItem, Unit

        flour = StockItem.objects.create(
            business=self.business,
            name="Refined Flour",
            unit=Unit.G,
            unit_family="weight",
            created_by=self.owner,
        )
        body = self.payload("Maida")
        body["ingredients"][0]["unit_family"] = "g"
        res = self.api.post(self.url, body, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["created_items"], 0)
        self.assertEqual(res.data["matched_existing"][0]["item"], "Refined Flour")
        self.assertEqual(self.dish.ingredients.get().stock_item_id, flour.id)
        self.assertEqual(StockItem.objects.filter(business=self.business).count(), 2)

    def test_turned_off_alias_item_is_reused_and_restored(self):
        from stock.models import StockItem, Unit

        curd = StockItem.objects.create(
            business=self.business,
            name="Curd",
            unit=Unit.G,
            unit_family="weight",
            created_by=self.owner,
            active=False,
        )
        res = self.api.post(self.url, self.payload("Yogurt"), format="json")
        self.assertEqual(res.status_code, 200, res.content)
        curd.refresh_from_db()
        self.assertTrue(curd.active)
        self.assertEqual(res.data["created_items"], 0)

    def test_new_item_gets_a_plain_name_and_the_note_goes_on_the_line(self):
        from stock.models import StockItem

        body = self.payload("Onion, sliced")
        body["recipes"][0]["main"]["note"] = "sliced"
        res = self.api.post(self.url, body, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        created = StockItem.objects.get(business=self.business, name="Onion")
        line = self.dish.ingredients.get()
        self.assertEqual(line.stock_item_id, created.id)
        self.assertEqual(line.note, "sliced")

    def test_one_new_name_and_its_alias_make_a_single_item(self):
        from stock.models import StockItem

        body = self.payload("Refined flour (maida) for paratha/wrap")
        body["ingredients"].append(
            {"key": "i2", "name": "All-purpose flour", "create": True, "unit_family": "g"}
        )
        body["recipes"][0]["others"] = [{"ingredient_key": "i2", "qty": "50"}]
        res = self.api.post(self.url, body, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(StockItem.objects.filter(business=self.business, name="Maida").exists())
        self.assertEqual(
            StockItem.objects.filter(business=self.business, name__icontains="flour").count(), 0
        )
        self.assertEqual(self.dish.ingredients.count(), 1)


class EkApplyBusinessIsolationTests(EkApplyDuplicateNameTests):
    """Matching and restoring never cross from one business to another."""

    def _other_business(self, name="Other"):
        from accounts.models import User
        from businesses.creation import create_business

        user = User.objects.create_user(mobile="9100004999", name="P", password="x-Pass-1")
        return create_business(user=user, name=name, business_type="cafe")

    def test_alias_does_not_link_to_another_businesss_item(self):
        from stock.models import StockItem, Unit

        other = self._other_business()
        theirs = StockItem.objects.create(
            business=other, name="Maida", unit=Unit.G, unit_family="weight", created_by=self.owner
        )
        body = self.payload("Refined flour")
        body["ingredients"][0]["unit_family"] = "g"
        res = self.api.post(self.url, body, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["created_items"], 1)
        mine = self.dish.ingredients.get().stock_item
        self.assertEqual(mine.business_id, self.business.id)
        self.assertNotEqual(mine.id, theirs.id)

    def test_other_businesss_turned_off_item_is_never_restored(self):
        from stock.models import StockItem, Unit

        other = self._other_business()
        theirs = StockItem.objects.create(
            business=other,
            name="Onion",
            unit=Unit.G,
            unit_family="weight",
            created_by=self.owner,
            active=False,
        )
        res = self.api.post(self.url, self.payload("Onion, sliced"), format="json")
        self.assertEqual(res.status_code, 200, res.content)
        theirs.refresh_from_db()
        self.assertFalse(theirs.active)
        self.assertEqual(self.dish.ingredients.get().stock_item.business_id, self.business.id)
