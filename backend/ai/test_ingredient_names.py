"""Plain ingredient names and the loose match used to link new ones to existing stock."""

from django.test import SimpleTestCase, TestCase

from ai.ingredient_names import display_name, match_key, split_note
from ai.matching import match_stock_item, stock_items_by_normalised_name


class IngredientNameTests(SimpleTestCase):
    def test_prep_notes_move_out_of_the_name(self):
        self.assertEqual(split_note("Onion, sliced"), ("Onion", "sliced"))
        self.assertEqual(split_note("Green chilli, chopped"), ("Green chilli", "chopped"))
        self.assertEqual(display_name("Refined flour (maida) for paratha/wrap"), "Maida")
        self.assertEqual(display_name("Roll wrap (paratha or tortilla)"), "Paratha")

    def test_aliases_plurals_and_case_share_one_key(self):
        self.assertEqual(match_key("Maida"), match_key("all-purpose flour"))
        self.assertEqual(match_key("Curd"), match_key("YOGURT"))
        self.assertEqual(match_key("Coriander"), match_key("cilantro"))
        self.assertEqual(match_key("Capsicum"), match_key("Bell peppers"))
        self.assertEqual(match_key("Chilli"), match_key("chili"))
        self.assertEqual(match_key("Cooking oil"), match_key("Refined oil"))
        self.assertEqual(match_key("Tomatoes"), match_key("tomato (ripe)"))

    def test_different_items_stay_apart(self):
        self.assertNotEqual(match_key("Coriander powder"), match_key("Coriander"))
        self.assertNotEqual(match_key("Chicken wings"), match_key("Chicken"))
        self.assertNotEqual(match_key("Coconut oil"), match_key("Cooking oil"))
        self.assertNotEqual(match_key("Rice flour"), match_key("Rice"))


class MatchExistingTests(TestCase):
    def test_matching_includes_turned_off_items_and_aliases(self):
        from accounts.models import User
        from businesses.creation import create_business
        from stock.models import StockItem, Unit

        owner = User.objects.create_user(mobile="9100004100", name="O", password="x-Pass-1")
        business = create_business(user=owner, name="Cafe", business_type="cafe")
        for name, active in (("Refined Flour", False), ("Curd", True)):
            StockItem.objects.create(
                business=business,
                name=name,
                unit=Unit.G,
                unit_family="weight",
                created_by=owner,
                active=active,
            )
        index = stock_items_by_normalised_name(business)
        self.assertEqual(match_stock_item(index, "Maida")[1], "Refined Flour")
        self.assertEqual(match_stock_item(index, "Yogurt")[1], "Curd")
        active_only = stock_items_by_normalised_name(business, include_inactive=False)
        self.assertIsNone(match_stock_item(active_only, "Maida"))
