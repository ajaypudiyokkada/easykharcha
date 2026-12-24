"""compose_family_recipes: dishes keep the ingredient their name promises, and the AI calls run
side by side."""

import threading
import time

from django.test import TestCase

from ai.models import AiFamilyRecipeCache
from ai.provider.base import AiCallResult
from ai.recipe_composer import compose_family_recipes


def _result(members, ingredients=None):
    return AiCallResult(
        data={
            "portion_label": "1 plate",
            "members": members,
            "ingredients": ingredients or [],
            "minor_ingredients": [],
        },
        model="test",
        input_tokens=1,
        output_tokens=1,
    )


def _member(dish, name="", unit="g", qty=0):
    return {
        "dish_name": dish,
        "main_item_name": name,
        "main_item_unit": unit,
        "main_item_qty": qty,
    }


def _ing(name, amount=100, unit="g"):
    return {
        "name": name,
        "amount": amount,
        "unit": unit,
        "role": "auxiliary",
        "confidence": 0.8,
        "matched_stock_name": None,
    }


def _family(name, dishes):
    return {"name": name, "type": "snack", "dishes": dishes}


def _run(families, compose):
    return compose_family_recipes(families, [], "cafe", [], business=None, compose_fn=compose)[
        "families"
    ]


class DishNamedIngredientTests(TestCase):
    def test_empty_main_takes_the_matching_shared_line(self):
        def compose(name, dishes, *_):
            return _result(
                [_member("Hakka Noodles")], [_ing("Noodles", 150), _ing("Spring onion", 20)]
            )

        fam = _run([_family("Noodles one", ["Hakka Noodles"])], compose)[0]
        member = fam["members"][0]
        self.assertEqual(member["main_item_name"], "Noodles")
        self.assertEqual(member["qty"], 150.0)
        self.assertEqual([i["name"] for i in fam["ingredients"]], ["Spring onion"])

    def test_missing_named_ingredient_is_added_as_main_with_a_default(self):
        def compose(name, dishes, *_):
            return _result([_member("Curd Rice")], [_ing("Salt", 2)])

        fam = _run([_family("Rice dishes", ["Curd Rice"])], compose)[0]
        member = fam["members"][0]
        self.assertIn(member["main_item_name"], {"Curd", "Rice"})
        self.assertGreater(member["qty"], 0)

    def test_main_that_already_matches_is_left_alone(self):
        def compose(name, dishes, *_):
            return _result([_member("Chicken Burger", "Chicken patty", "g", 90)])

        fam = _run([_family("Burgers", ["Chicken Burger"])], compose)[0]
        self.assertEqual(fam["members"][0]["main_item_name"], "Chicken patty")

    def test_a_dish_with_no_named_ingredient_keeps_an_empty_main(self):
        def compose(name, dishes, *_):
            return _result([_member("Masala Chai")])

        fam = _run([_family("Drinks", ["Masala Chai"])], compose)[0]
        self.assertEqual(fam["members"][0]["main_item_name"], "")


class ParallelCallTests(TestCase):
    def test_uncached_families_run_together_and_in_order(self):
        AiFamilyRecipeCache.objects.all().delete()
        lock = threading.Lock()
        state = {"now": 0, "peak": 0}

        def compose(name, dishes, *_):
            with lock:
                state["now"] += 1
                state["peak"] = max(state["peak"], state["now"])
            time.sleep(0.2)
            with lock:
                state["now"] -= 1
            return _result([_member(dishes[0], "Tea leaves", "g", 3)])

        families = [_family(f"Fam {i}", [f"Dish {i}"]) for i in range(3)]
        started = time.monotonic()
        out = _run(families, compose)
        self.assertGreaterEqual(state["peak"], 2)
        self.assertLess(time.monotonic() - started, 0.55)  # not 3 x 0.2 one after another
        self.assertEqual([f["name"] for f in out], ["Fam 0", "Fam 1", "Fam 2"])
