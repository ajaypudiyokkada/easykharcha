"""R6 "Say it": ai/speech.py and POST ai/recipe-from-speech/ (the AI is mocked).
Run with: python manage.py test ai.test_recipe_speech"""

from decimal import Decimal
from unittest import mock

from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from accounts.models import User
from ai.provider.base import AiCallResult
from ai.provider.errors import AiProviderCallError
from ai.speech import fake_parse
from businesses.creation import create_business
from businesses.plans import plan_def, usage_row
from stock.models import SellItem, StockItem

SENTENCE = "Chicken roll mein ek paratha, pachasi gram tikka, aur bees gram mayo"


def _result(dish, *items):
    return AiCallResult(
        data={
            "dish_name": dish,
            "items": [dict(zip(("name", "quantity", "unit"), i, strict=False)) for i in items],
        },
        model="test",
        input_tokens=10,
        output_tokens=5,
    )


class FakeParserTests(SimpleTestCase):
    def test_hindi_number_words_and_units(self):
        parsed = fake_parse(SENTENCE)
        self.assertEqual(parsed["dish_name"], "Chicken Roll")
        self.assertEqual(
            [(i["name"], i["quantity"], i["unit"]) for i in parsed["items"]],
            [("paratha", 1.0, "piece"), ("tikka", 85.0, "g"), ("mayo", 20.0, "g")],
        )

    def test_english_and_kilos(self):
        parsed = fake_parse("Fried rice: 2 kg rice and 500 ml oil, do packet noodles")
        self.assertEqual(parsed["dish_name"], "Fried Rice")
        self.assertEqual(
            [(i["name"], i["quantity"], i["unit"]) for i in parsed["items"]],
            [("rice", 2.0, "kg"), ("oil", 500.0, "ml"), ("noodles", 2.0, "packet")],
        )


class SpeechEndpointTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100009600", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Roll Co", business_type="cafe")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.url = f"/api/v1/businesses/{self.business.id}/ai/recipe-from-speech/"
        make = lambda name, unit, family: StockItem.objects.create(  # noqa: E731
            business=self.business, name=name, unit=unit, unit_family=family, created_by=self.owner
        )
        self.paratha = make("Paratha", "piece", "count")
        self.tikka = make("Chicken tikka", "g", "weight")
        self.mayo = make("Mayonnaise", "g", "weight")
        self.dish = SellItem.objects.create(
            business=self.business,
            name="Chicken Roll",
            selling_price=Decimal("120"),
            created_by=self.owner,
        )

    def say(self, text=SENTENCE, **extra):
        return self.api.post(self.url, {"text": text, **extra}, format="json")

    def used(self):
        return usage_row(self.business).ai_photos_used

    def test_a_spoken_recipe_becomes_three_lines_matched_to_stock(self):
        answer = _result(
            "Chicken roll", ("paratha", 1, "piece"), ("tikka", 85, "g"), ("mayo", 20, "g")
        )
        with mock.patch("ai.views.parse_recipe_speech", return_value=answer):
            res = self.say()
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertEqual(body["dish"], {"id": self.dish.id, "name": "Chicken Roll"})
        got = [
            (row["name"], row["matched_stock_item_id"], row["base_quantity"], row["is_new"])
            for row in body["lines"]
        ]
        self.assertEqual(
            got,
            [
                ("Paratha", self.paratha.id, "1.000", False),
                ("Chicken tikka", self.tikka.id, "85.000", False),
                ("Mayonnaise", self.mayo.id, "20.000", False),
            ],
        )

    def test_the_offline_parser_gives_the_same_three_lines_through_the_fake_provider(self):
        with self.settings(AI_FAKE=True):
            body = self.say().json()
        self.assertEqual(
            [row["matched_stock_item_id"] for row in body["lines"]],
            [self.paratha.id, self.tikka.id, self.mayo.id],
        )
        self.assertEqual(body["dish"]["id"], self.dish.id)

    def test_an_unknown_item_stays_new_until_the_owner_saves(self):
        answer = _result("Chicken roll", ("schezwan paste", 30, "g"), ("salt", 2, "g"))
        before = StockItem.objects.count()
        with mock.patch("ai.views.parse_recipe_speech", return_value=answer):
            lines = self.say().json()["lines"]
        self.assertEqual(
            [(row["name"], row["is_new"], row["matched_stock_item_id"]) for row in lines],
            [("Schezwan paste", True, None), ("Salt", True, None)],
        )
        self.assertEqual((lines[0]["base_unit"], lines[0]["base_quantity"]), ("g", "30"))
        self.assertEqual(
            [row["consumable"] for row in lines], [False, True]
        )  # salt goes under Other items
        self.assertEqual(StockItem.objects.count(), before)  # nothing was created

    def test_it_counts_as_one_ai_use_and_stops_at_the_limit(self):
        answer = _result("Chicken roll", ("paratha", 1, "piece"))
        with mock.patch("ai.views.parse_recipe_speech", return_value=answer):
            self.assertEqual(self.used(), 0)
            self.say()
            self.assertEqual(self.used(), 1)
            # At the limit: the plan's usual message, and no AI call is made.
            row = usage_row(self.business)
            row.ai_photos_used = plan_def(self.business).ai_photos
            row.save(update_fields=["ai_photos_used"])
        with mock.patch("ai.views.parse_recipe_speech", side_effect=AssertionError("no call")):
            res = self.say()
        self.assertEqual(res.status_code, 403)
        self.assertIn("photo readings", res.json()["error"]["message"])

    def test_a_failed_reading_gives_the_use_back(self):
        with mock.patch("ai.views.parse_recipe_speech", side_effect=AiProviderCallError("x")):
            res = self.say()
        self.assertGreaterEqual(res.status_code, 500)
        self.assertEqual(self.used(), 0)

    def test_a_given_dish_wins_and_an_unknown_dish_name_asks_which(self):
        answer = _result("Something else entirely", ("paratha", 1, "piece"))
        with mock.patch("ai.views.parse_recipe_speech", return_value=answer):
            asked = self.say().json()
            given = self.say(sell_item_id=self.dish.id).json()
        self.assertIsNone(asked["dish"])
        self.assertEqual(asked["dish_name"], "Something else entirely")
        self.assertEqual(given["dish"]["id"], self.dish.id)

    def test_a_unit_that_does_not_fit_is_flagged_not_converted(self):
        answer = _result("Chicken roll", ("paratha", 50, "g"))
        with mock.patch("ai.views.parse_recipe_speech", return_value=answer):
            line = self.say().json()["lines"][0]
        self.assertIsNone(line["base_quantity"])
        self.assertTrue(line["problem"])

    def test_only_someone_who_manages_dishes_may_use_it_and_text_is_required(self):
        stranger = User.objects.create_user(mobile="9100009601", name="S", password="x-Pass-1")
        client = APIClient()
        client.force_authenticate(stranger)
        self.assertIn(
            client.post(self.url, {"text": SENTENCE}, format="json").status_code, (403, 404)
        )
        self.assertEqual(self.say(text="  ").status_code, 400)
