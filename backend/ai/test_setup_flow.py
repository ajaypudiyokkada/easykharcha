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
