"""Count sheet photo import fixes, run on the lines of a real 37-line handwritten sheet (a bar and
grill): several photos in one import, units that are asked about instead of guessed, brands kept,
suggestions only for the same product, many lines on one item, and pack sizes."""

import io
from decimal import Decimal

from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from businesses.models import BusinessUsage
from countimport.brands import trusted_english
from countimport.matching import product_words, same_product
from countimport.models import CountUnitWord
from counts.models import StockCount
from stock.models import StockItem, Unit

BASE = "/api/v1/businesses"


def _jpeg(colour=(200, 200, 200), size=(64, 64)) -> io.BytesIO:
    buffer = io.BytesIO()
    Image.new("RGB", size, colour).save(buffer, format="JPEG")
    buffer.seek(0)
    buffer.name = "sheet.jpg"
    return buffer


@override_settings(AI_FAKE=True)
class CountSheetFixesTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100005100", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Wings", business_type="restaurant")
        self.business.plan = "growth"  # AI photo reading is a Growth feature
        self.business.save(update_fields=["plan"])
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

        def item(name, unit, family):
            return StockItem.objects.create(
                business=self.business,
                name=name,
                unit=unit,
                unit_family=family,
                created_by=self.owner,
            )

        self.coffee = item("Coffee powder", Unit.G, "weight")
        self.soy = item("Soy sauce", Unit.ML, "volume")
        self.cheese = item("Cheese slice", Unit.PIECE, "count")
        self.pulpy = item("Pulpy Orange", Unit.CAN, "count")
        self.water = item("Water bottle", Unit.BOTTLE, "count")
        self.onion = item("Onion", Unit.G, "weight")
        self.sugar = item("Sugar", Unit.G, "weight")
        self.fastup = item("Fast & Up", Unit.PIECE, "count")
        self.canned = item("Canned drink", Unit.CAN, "count")

    # --- helpers -------------------------------------------------------------------------------

    def upload(self, fixture, pages=1):
        files = [_jpeg((200 - 30 * i, 200, 200)) for i in range(pages)]
        response = self.client.post(
            f"{BASE}/{self.business.id}/stock-count-imports/",
            {"file": files, "fixture": fixture},
            format="multipart",
        )
        self.assertEqual(response.status_code, 202, response.content)
        return response.json()

    def evaluate(self, imp_id, lines=None, unit_words=None):
        body = {"lines": lines or []}
        if unit_words is not None:
            body["unit_words"] = unit_words
        response = self.client.post(
            f"{BASE}/{self.business.id}/stock-count-imports/{imp_id}/evaluate/", body, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def two_pages(self):
        imp = self.upload("wings_page_1,wings_page_2", pages=2)
        self.assertEqual(imp["status"], "ready", imp)
        return imp

    @staticmethod
    def by_name(lines):
        return {ln["name_as_written"]: ln for ln in lines}

    # --- 1. several photos ------------------------------------------------------------------------

    def test_two_photos_are_read_into_one_list_in_page_order_without_the_overlap(self):
        imp = self.two_pages()
        names = [ln["name_as_written"] for ln in imp["draft"]["lines"]]
        self.assertEqual(len(names), 16)  # 7 + 10, minus the one repeated line
        self.assertEqual(names[0], "Coffe Powder")
        self.assertEqual(names[6], "Fast up (orange)")
        self.assertEqual(names[7], "Coca Cola (Canned)")
        self.assertEqual(names.count("Fast up (orange)"), 1)
        self.assertEqual(imp["photo_count"], 2)
        self.assertEqual(imp["draft"]["counts"]["duplicates_dropped"], 1)
        self.assertEqual(imp["draft"]["pages"], {"total": 2, "unreadable": []})

    def test_every_page_is_a_photo_on_the_plan_allowance(self):
        def used():
            row = BusinessUsage.objects.filter(business=self.business).first()
            return row.ai_photos_used if row else 0

        before = used()
        self.two_pages()
        self.assertEqual(used(), before + 2)

    def test_the_photo_of_each_page_can_be_opened(self):
        imp = self.two_pages()
        for page in (1, 2):
            response = self.client.get(
                f"{BASE}/{self.business.id}/stock-count-imports/{imp['id']}/photo/?page={page}"
            )
            self.assertEqual(response.status_code, 200)

    def test_too_many_photos_are_refused(self):
        response = self.client.post(
            f"{BASE}/{self.business.id}/stock-count-imports/",
            {"file": [_jpeg() for _ in range(9)]},
            format="multipart",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "TOO_MANY_PHOTOS")

    # --- 2. units are asked, not guessed -----------------------------------------------------------

    def test_pc_and_no_unit_are_not_clear_but_kg_and_ml_are(self):
        imp = self.two_pages()
        lines = self.by_name(self.evaluate(imp["id"])["lines"])
        self.assertFalse(lines["Coffe Powder"]["unit_clear"])
        self.assertEqual(lines["Coffe Powder"]["unit_word"], "pc")
        self.assertEqual(lines["Coffe Powder"]["unit_state"], "unit_not_clear")
        self.assertFalse(lines["Ketchup"]["unit_clear"])
        self.assertEqual(lines["Ketchup"]["quantity"], 0.5)
        self.assertEqual(lines["Ketchup"]["unit_state"], "unit_not_clear")
        self.assertFalse(lines["Fanta"]["unit_clear"])  # no unit written
        self.assertEqual(lines["Fanta"]["unit_word"], "(none)")
        self.assertTrue(lines["Tea Powder"]["unit_clear"])  # ml
        self.assertEqual(lines["Tea Powder"]["unit_as_written"], "ml")
        self.assertTrue(lines["Onion"]["unit_clear"])
        self.assertEqual(lines["Onion"]["unit_state"], "ok")
        self.assertEqual(lines["Onion"]["base_quantity"], "1000.000")

    def test_one_question_per_written_word_not_per_line(self):
        imp = self.two_pages()
        questions = {q["word"]: q for q in self.evaluate(imp["id"])["unit_questions"]}
        # PC: Coffee powder, BBQ sauce, Nacho cheese sauce, Ketchup.  (none): 3 Fast&Up, 5 drinks, Water.
        self.assertEqual(set(questions), {"pc", "(none)"})
        self.assertEqual(questions["pc"]["lines"], 4)
        self.assertEqual(questions["(none)"]["lines"], 9)
        self.assertEqual(questions["pc"]["written"].lower(), "pc")
        self.assertIsNone(questions["pc"]["answer"])

    def test_the_answer_to_a_word_applies_to_every_line_that_used_it(self):
        imp = self.two_pages()
        lines = self.by_name(self.evaluate(imp["id"], unit_words={"pc": "pack"})["lines"])
        for name in ("BBQ Sauch", "Nacho Cheese Sauch", "Ketchup", "Coffe Powder"):
            self.assertEqual(lines[name]["unit_as_written"], "packet", name)
            self.assertEqual(lines[name]["unit_answered_by"], "word")
            self.assertNotEqual(lines[name]["unit_state"], "unit_not_clear", name)
        self.assertEqual(lines["Fanta"]["unit_state"], "unit_not_clear")  # another word, unanswered

    def test_one_line_can_still_be_changed_after_the_word_was_answered(self):
        imp = self.two_pages()
        lines = self.by_name(
            self.evaluate(
                imp["id"],
                lines=[
                    {
                        "line_id": self.line_id(imp, "Ketchup"),
                        "decision": "item",
                        "stock_item_id": self.sugar.id,
                        "unit": "bottle",
                    }
                ],
                unit_words={"pc": "pack"},
            )["lines"]
        )
        self.assertEqual(lines["Ketchup"]["unit_answered_by"], "line")
        self.assertEqual(lines["Ketchup"]["unit_as_written"], "bottle")
        self.assertEqual(lines["BBQ Sauch"]["unit_answered_by"], "word")

    @staticmethod
    def line_id(imp, name):
        return next(ln["line_id"] for ln in imp["draft"]["lines"] if ln["name_as_written"] == name)

    def test_a_pack_on_an_item_with_no_pack_size_asks_how_much_is_in_it(self):
        imp = self.two_pages()
        coffee_line = self.line_id(imp, "Coffe Powder")
        decision = {
            "line_id": coffee_line,
            "decision": "item",
            "stock_item_id": self.coffee.id,
        }
        line = self.by_name(self.evaluate(imp["id"], [decision], {"pc": "pack"})["lines"])[
            "Coffe Powder"
        ]
        self.assertEqual(line["unit_state"], "needs_pack_size")
        # 1 pack = 200 g
        decision["pack_size_base_qty"] = "200"
        line = self.by_name(self.evaluate(imp["id"], [decision], {"pc": "pack"})["lines"])[
            "Coffe Powder"
        ]
        self.assertEqual(line["unit_state"], "ok")
        self.assertEqual(line["base_quantity"], "200.000")

    def test_a_piece_on_a_weight_item_asks_how_many_grams(self):
        imp = self.two_pages()
        decision = {"line_id": self.line_id(imp, "Coffe Powder"), "decision": "item",
                    "stock_item_id": self.coffee.id, "pack_size_base_qty": "50"}  # fmt: skip
        line = self.by_name(self.evaluate(imp["id"], [decision], {"pc": "piece"})["lines"])[
            "Coffe Powder"
        ]
        self.assertEqual(line["base_quantity"], "50.000")

    def test_sugar_in_ml_is_flagged_against_a_weight_item(self):
        imp = self.two_pages()
        decision = {"line_id": self.line_id(imp, "Sugar"), "decision": "item",
                    "stock_item_id": self.sugar.id}  # fmt: skip
        line = self.by_name(self.evaluate(imp["id"], [decision])["lines"])["Sugar"]
        self.assertEqual(line["unit_state"], "unit_mismatch")

    # --- 3. brand names ---------------------------------------------------------------------------

    def test_brand_names_are_kept_and_spelling_is_fixed(self):
        imp = self.two_pages()
        lines = self.by_name(imp["draft"]["lines"])
        self.assertEqual(lines["Fast up (Fuel)"]["name_english"], "Fast&Up (Fuel)")
        self.assertEqual(lines["Fast UP (Lemon)"]["name_english"], "Fast&Up (Lemon)")
        self.assertEqual(lines["BBQ Sauch"]["name_english"], "BBQ Sauce")

    def test_a_swapped_brand_is_dropped_and_the_written_name_is_used(self):
        imp = self.upload("wings_brand_swap")
        lines = self.by_name(imp["draft"]["lines"])
        self.assertNotIn("name_english", lines["Fast up"])
        self.assertNotIn("name_english", lines["Sprite"])
        self.assertIsNone(trusted_english("Fast up", "7UP"))
        self.assertEqual(trusted_english("Fast up", "Fast&Up"), "Fast&Up")
        self.assertEqual(trusted_english("प्याज़", "Onion"), "Onion")

    # --- 4 and 6. only the same product is suggested -----------------------------------------------

    def match_of(self, imp, name):
        return self.by_name(imp["draft"]["lines"])[name]["match"]

    def test_a_different_powder_sauce_or_drink_is_never_a_match(self):
        imp = self.two_pages()
        tea = self.by_name(self.evaluate(imp["id"])["lines"])["Tea Powder"]
        self.assertEqual(tea["match"]["status"], "new_item")
        self.assertEqual(tea["suggested_new_item"]["name"], "Tea Powder")
        self.assertEqual(tea["suggested_new_item"]["unit"], "ml")
        bbq = self.match_of(imp, "BBQ Sauch")
        self.assertEqual(bbq["status"], "new_item")  # Soy sauce is another sauce
        nacho = self.match_of(imp, "Nacho Cheese Sauch")
        self.assertEqual(nacho["status"], "new_item")  # Cheese slice is not a cheese sauce
        self.assertEqual(
            self.by_name(imp["draft"]["lines"])["BBQ Sauch"]["suggested_new_item"]["name"],
            "BBQ Sauce",
        )

    def test_the_same_product_with_a_typo_is_suggested(self):
        imp = self.two_pages()
        coffee = self.match_of(imp, "Coffe Powder")
        self.assertIn(coffee["status"], ("matched", "check_match"))
        self.assertEqual(coffee["stock_item_id"], self.coffee.id)

    def test_water_1l_suggests_water_bottle(self):
        imp = self.two_pages()
        water = self.match_of(imp, "Water (1L)")
        self.assertEqual(water["status"], "check_match")
        self.assertEqual(water["stock_item_id"], self.water.id)

    def test_fast_up_orange_is_not_pulpy_orange(self):
        imp = self.two_pages()
        orange = self.match_of(imp, "Fast up (orange)")
        self.assertNotEqual(orange["stock_item_id"], self.pulpy.id)
        self.assertEqual(self.match_of(imp, "Fast up (Fuel)")["stock_item_id"], self.fastup.id)

    def test_same_product_rule_on_the_names_from_the_sheet(self):
        for a, b in (
            ("Tea Powder", "Coffee powder"),
            ("BBQ Sauce", "Soy sauce"),
            ("Nacho Cheese Sauce", "Cheese slice"),
            ("Schezwan sauce", "Chilli sauce"),
            ("Sprite bottle", "Water bottle"),
            ("Fast&Up Orange", "Pulpy Orange"),
        ):
            self.assertFalse(same_product(a, b), (a, b))
        for a, b in (
            ("Coffe Powder", "Coffee powder"),
            ("Water (1L)", "Water bottle"),
            ("Tomatoes", "Tomato"),
            ("Chilly sauce", "Chilli sauce"),
        ):
            self.assertTrue(same_product(a, b), (a, b))
        self.assertEqual(product_words("Water (1L)"), ["water"])

    # --- 5. many lines on one item -----------------------------------------------------------------

    def pick(self, imp, names, item):
        return [
            {"line_id": self.line_id(imp, n), "decision": "item", "stock_item_id": item.id}
            for n in names
        ]

    def test_three_fast_up_lines_add_up_to_74(self):
        imp = self.two_pages()
        names = ["Fast up (Fuel)", "Fast UP (Lemon)", "Fast up (orange)"]
        result = self.evaluate(imp["id"], self.pick(imp, names, self.fastup), {"(none)": "piece"})
        lines = self.by_name(result["lines"])
        for name in names:
            group = lines[name]["group_total"]
            self.assertEqual((group["lines"], group["total"], group["unit"]), (3, "74", "piece"))
            self.assertIn("listed_twice", lines[name]["flags"])

    def test_five_drinks_add_up_to_162_cans(self):
        imp = self.two_pages()
        names = ["Coca Cola (Canned)", "Sprite (canned)", "Diet Coke", "Fanta", "Zero Coke"]
        result = self.evaluate(imp["id"], self.pick(imp, names, self.canned), {"(none)": "can"})
        group = self.by_name(result["lines"])["Diet Coke"]["group_total"]
        self.assertEqual((group["lines"], group["total"], group["unit"]), (5, "162", "can"))

    def test_no_total_until_every_line_has_a_unit(self):
        imp = self.two_pages()
        names = ["Coca Cola (Canned)", "Sprite (canned)"]
        result = self.evaluate(imp["id"], self.pick(imp, names, self.canned))
        self.assertIsNone(self.by_name(result["lines"])["Sprite (canned)"]["group_total"]["total"])

    def confirm(self, imp, lines, **extra):
        body = {
            "idempotency_key": "key-" + str(imp["id"]),
            "count_date": "2026-12-20",
            "count_type": "opening",
            "lines": lines,
            **extra,
        }
        return self.client.post(
            f"{BASE}/{self.business.id}/stock-count-imports/{imp['id']}/confirm/",
            body,
            format="json",
        )

    def skips(self, imp, keep):
        return [
            {"line_id": ln["line_id"], "decision": "skip"}
            for ln in imp["draft"]["lines"]
            if ln["line_id"] not in {k["line_id"] for k in keep}
        ]

    def test_confirm_adds_the_lines_together_and_saves_the_count(self):
        imp = self.two_pages()
        names = ["Fast up (Fuel)", "Fast UP (Lemon)", "Fast up (orange)"]
        keep = self.pick(imp, names, self.fastup)
        response = self.confirm(imp, keep + self.skips(imp, keep), unit_words={"(none)": "piece"})
        self.assertEqual(response.status_code, 201, response.content)
        count = StockCount.objects.get(id=response.json()["id"])
        self.assertEqual(count.lines.get(stock_item=self.fastup).counted_qty, Decimal(74))

    # --- 2 and 7. never save an unclear unit; remember answers and pack sizes -----------------------

    def test_a_line_with_an_unclear_unit_cannot_be_saved(self):
        imp = self.two_pages()
        keep = self.pick(imp, ["Ketchup"], self.sugar)
        response = self.confirm(imp, keep + self.skips(imp, keep))
        self.assertEqual(response.status_code, 422)
        self.assertIn("unit_not_clear", response.content.decode())

    def test_the_answer_for_a_word_is_remembered_for_the_next_sheet(self):
        imp = self.two_pages()
        keep = [
            {
                "line_id": self.line_id(imp, "Coffe Powder"),
                "decision": "item",
                "stock_item_id": self.coffee.id,
                "pack_size_base_qty": "200",
            }
        ]
        response = self.confirm(imp, keep + self.skips(imp, keep), unit_words={"pc": "pack"})
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(
            CountUnitWord.objects.get(business=self.business, word="pc").unit, "packet"
        )
        self.coffee.refresh_from_db()
        self.assertEqual(self.coffee.pack_size_base_qty, Decimal(200))  # reused on later counts

        again = self.upload("wings_page_1")
        questions = {q["word"]: q for q in self.evaluate(again["id"])["unit_questions"]}
        self.assertEqual(questions["pc"]["remembered"], "packet")
        self.assertEqual(questions["pc"]["answer"], "packet")  # pre-filled, still changeable
        changed = {
            q["word"]: q
            for q in self.evaluate(again["id"], unit_words={"pc": "bottle"})["unit_questions"]
        }
        self.assertEqual(changed["pc"]["answer"], "bottle")

    def test_a_pack_size_is_not_saved_when_the_owner_unticks_remember(self):
        imp = self.two_pages()
        keep = [
            {
                "line_id": self.line_id(imp, "Coffe Powder"),
                "decision": "item",
                "stock_item_id": self.coffee.id,
                "pack_size_base_qty": "200",
                "remember_pack_size": False,
            }
        ]
        response = self.confirm(imp, keep + self.skips(imp, keep), unit_words={"pc": "pack"})
        self.assertEqual(response.status_code, 201, response.content)
        self.coffee.refresh_from_db()
        self.assertIsNone(self.coffee.pack_size_base_qty)

    # --- 8. new items take the unit the owner chose --------------------------------------------------

    def test_a_new_item_is_made_with_the_unit_chosen_and_never_with_an_unclear_one(self):
        imp = self.two_pages()
        bbq_id = self.line_id(imp, "BBQ Sauch")
        spec = {"name": "BBQ Sauce", "unit": "bottle", "category": None}
        new = {"line_id": bbq_id, "decision": "new_item", "new_item": spec}
        result = self.evaluate(imp["id"], [new], {"pc": "bottle"})
        line = self.by_name(result["lines"])["BBQ Sauch"]
        self.assertEqual(line["unit_state"], "ok")
        # The unit of the line is still unclear until the word is answered: it cannot be saved.
        keep = [new]
        response = self.confirm(imp, keep + self.skips(imp, keep))
        self.assertEqual(response.status_code, 422)
        response = self.confirm(imp, keep + self.skips(imp, keep), unit_words={"pc": "bottle"})
        self.assertEqual(response.status_code, 201, response.content)
        created = StockItem.objects.get(business=self.business, name="BBQ Sauce")
        self.assertEqual(created.unit, "bottle")
