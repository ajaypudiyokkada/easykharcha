"""Confirm must never 500. These post the request shapes a real sheet produced (Bangalore Wings,
import 4: new items counted in pack / can / bottle, pack sizes with and without a line unit, several
lines on one item, skips) and check each one either saves or is refused with a per-line reason."""

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from counts.models import StockCount
from stock.models import StockItem, Unit

from .test_count_sheet_fixes import BASE, _jpeg

NO_UNIT_ANSWERS = {"pc": "pack", "(none)": "pack"}


@override_settings(AI_FAKE=True)
class ConfirmShapesTests(TestCase):
    def setUp(self):
        # The per-business daily photo cap is counted in the cache, which tests share: start clean and
        # leave it clean, or these uploads use up the allowance of the tests that run after them.
        cache.clear()
        self.addCleanup(cache.clear)
        self.owner = User.objects.create_user(mobile="9100005200", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Wings", business_type="restaurant")
        self.business.plan = "growth"
        self.business.save(update_fields=["plan"])
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.client.raise_request_exception = False  # a crash must show as a 500, not an exception

        def item(name, unit, family):
            return StockItem.objects.create(
                business=self.business,
                name=name,
                unit=unit,
                unit_family=family,
                created_by=self.owner,
            )

        self.coffee = item("Coffee powder", Unit.G, "weight")
        self.watermelon = item("Watermelon", Unit.PIECE, "count")
        self.fastup = item("Fast & Up", Unit.PIECE, "count")
        self.nuggets = item("Veg nuggets", Unit.PIECE, "count")

    # --- helpers -------------------------------------------------------------------------------

    def sheet(self):
        response = self.client.post(
            f"{BASE}/{self.business.id}/stock-count-imports/",
            {
                "file": [_jpeg((200, 200, 200)), _jpeg((170, 200, 200))],
                "fixture": "wings_page_1,wings_page_2",
            },
            format="multipart",
        )
        self.assertEqual(response.status_code, 202, response.content)
        return response.json()

    def confirm(self, shapes: dict, unit_words=None):
        """shapes: {written name: line entry without line_id}. Every other line is skipped."""
        imp = self.sheet()
        lines = []
        for ln in imp["draft"]["lines"]:
            entry = shapes.get(ln["name_as_written"], {"decision": "skip"})
            lines.append({"line_id": ln["line_id"], **entry})
        body = {
            "idempotency_key": f"k-{imp['id']}",
            "count_date": "2026-12-20",
            "count_type": "opening",
            "lines": lines,
            "unit_words": unit_words if unit_words is not None else NO_UNIT_ANSWERS,
        }
        response = self.client.post(
            f"{BASE}/{self.business.id}/stock-count-imports/{imp['id']}/confirm/",
            body,
            format="json",
        )
        return imp, response

    @staticmethod
    def new(name, item_unit, **extra):
        return {"decision": "new_item", "new_item": {"name": name, "unit": item_unit}, **extra}

    def assert_saved_or_refused(self, response):
        """Never a 500. Refused means 4xx with a reason on a line; nothing is saved then."""
        self.assertLess(response.status_code, 500, response.content[:500])
        if response.status_code >= 400:
            body = response.json()
            self.assertIn("error", body)
            self.assertTrue(body.get("row_errors"), body)
            self.assertFalse(StockCount.objects.filter(business=self.business).exists())

    # --- the shapes from the real request ----------------------------------------------------------

    def test_new_item_in_packs_with_a_line_unit(self):
        _, response = self.confirm(
            {"Tea Powder": self.new("Chicken Momo", "pack", unit="pack", pack_size_base_qty="1")}
        )
        self.assert_saved_or_refused(response)

    def test_new_item_counted_in_its_own_pack_unit_needs_no_pack_size(self):
        _, response = self.confirm({"Tea Powder": self.new("Chicken Momo", "pack", unit="pack")})
        self.assertEqual(response.status_code, 201, response.content)

    def test_new_item_in_packs_with_no_line_unit(self):
        names = ["BBQ Sauch", "Nacho Cheese Sauch", "Ketchup"]
        shapes = {
            n: self.new(f"Sauce {i}", "pack", pack_size_base_qty="1") for i, n in enumerate(names)
        }
        _, response = self.confirm(shapes)
        self.assert_saved_or_refused(response)

    def test_new_item_in_cans_and_bottles(self):
        shapes = {
            "Diet Coke": self.new("Diet Coke Can", "can", pack_size_base_qty="1"),
            "Sprite (canned)": self.new("Sprite Pet Bottle", "bottle", pack_size_base_qty="1"),
            "Fanta": self.new("Fanta Pet Bottle", "bottle", pack_size_base_qty="1"),
        }
        _, response = self.confirm(shapes)
        self.assert_saved_or_refused(response)

    def test_new_item_in_grams_with_a_pack_size_and_no_line_unit(self):
        _, response = self.confirm(
            {"Tea Powder": self.new("Cheese blend", "g", pack_size_base_qty="1000")},
            unit_words={"pc": "pack", "(none)": "pack", "ml": "ml"},
        )
        self.assert_saved_or_refused(response)

    def test_new_item_in_kg_counted_in_packs(self):
        _, response = self.confirm(
            {"Onion": self.new("Maida", "kg", unit="pack", pack_size_base_qty="500")}
        )
        self.assert_saved_or_refused(response)

    def test_existing_item_with_a_pack_size_and_no_line_unit(self):
        shapes = {
            "Coffe Powder": {
                "decision": "item",
                "stock_item_id": self.coffee.id,
                "pack_size_base_qty": "2",
            },
            "Zero Coke": {
                "decision": "item",
                "stock_item_id": self.nuggets.id,
                "pack_size_base_qty": "2",
            },
        }
        _, response = self.confirm(shapes)
        self.assert_saved_or_refused(response)

    def test_existing_piece_item_with_a_pack_size_of_one(self):
        shapes = {
            "Ketchup": {
                "decision": "item",
                "stock_item_id": self.watermelon.id,
                "unit": "piece",
                "pack_size_base_qty": "1",
            }
        }
        _, response = self.confirm(shapes)
        self.assert_saved_or_refused(response)

    def test_two_lines_on_one_existing_item_counted_in_bottles(self):
        shapes = {
            name: {
                "decision": "item",
                "stock_item_id": self.fastup.id,
                "unit": "bottle",
                "pack_size_base_qty": "1",
            }
            for name in ("Fast UP (Lemon)", "Fast up (orange)")
        }
        _, response = self.confirm(shapes)
        self.assert_saved_or_refused(response)

    def test_existing_item_counted_in_bottles_when_its_own_unit_is_piece(self):
        shapes = {
            "Sprite (canned)": {
                "decision": "item",
                "stock_item_id": self.watermelon.id,
                "unit": "bottle",
            }
        }
        _, response = self.confirm(shapes)
        self.assert_saved_or_refused(response)

    def test_skipping_lines_alongside_counted_ones(self):
        shapes = {
            "Onion": {"decision": "new_item", "new_item": {"name": "Onion red", "unit": "kg"}}
        }
        _, response = self.confirm(shapes)
        self.assertEqual(response.status_code, 201, response.content)

    def test_a_quantity_too_large_for_the_database_is_refused_on_its_line(self):
        _, response = self.confirm(
            {
                "Onion": {
                    "decision": "new_item",
                    "quantity": "99999999",
                    "new_item": {"name": "Onion red", "unit": "kg"},
                }
            }
        )
        self.assertEqual(response.status_code, 422, response.content)
        self.assertTrue(response.json()["row_errors"])
        self.assertFalse(StockCount.objects.exists())

    def test_a_pack_size_that_is_not_a_number_is_refused_on_its_line(self):
        _, response = self.confirm(
            {
                "Onion": {
                    "decision": "item",
                    "stock_item_id": self.coffee.id,
                    "pack_size_base_qty": "abc",
                }
            }
        )
        self.assertLess(response.status_code, 500, response.content[:300])

    def test_a_save_error_nobody_foresaw_is_refused_not_a_500(self):
        from unittest import mock

        from django.db import DataError

        with mock.patch("countimport.confirm.create_count", side_effect=DataError("overflow")):
            _, response = self.confirm(
                {
                    "Onion": {"decision": "skip"},
                    "Sugar": {"decision": "item", "stock_item_id": self.coffee.id, "unit": "g"},
                }
            )
        self.assertEqual(response.status_code, 422, response.content)
        self.assertTrue(response.json()["row_errors"])

    def test_the_import_lock_covers_only_the_import_row(self):
        """Postgres: FOR UPDATE cannot be applied to the nullable side of an outer join. SQLite has no
        row locks, so check the query itself asks for `FOR UPDATE OF <this table>` only."""
        from countimport.confirm import locked_imports

        self.assertEqual(locked_imports().query.select_for_update_of, ("self",))

    def test_confirming_a_count_import_end_to_end(self):
        """Upload, review, confirm: saved once, replayed safely. CI runs this on Postgres, where the
        row lock on the import is real."""
        imp, response = self.confirm(
            {
                "Onion": {"decision": "new_item", "new_item": {"name": "Onion red", "unit": "kg"}},
                "Sugar": {"decision": "item", "stock_item_id": self.coffee.id, "unit": "g"},
            }
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["items_counted"], 2)
        again = self.client.post(
            f"{BASE}/{self.business.id}/stock-count-imports/{imp['id']}/confirm/",
            {
                "idempotency_key": f"k-{imp['id']}",
                "count_date": "2026-12-20",
                "count_type": "opening",
                "lines": [],
            },
            format="json",
        )
        self.assertLess(again.status_code, 300, again.content)
        self.assertEqual(StockCount.objects.filter(business=self.business).count(), 1)

    def test_an_unexpected_error_is_a_json_server_error_not_an_html_page(self):
        from unittest import mock

        with mock.patch("countimport.confirm._confirm", side_effect=RuntimeError("boom")):
            _, response = self.confirm({"Onion": {"decision": "skip"}})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response["Content-Type"], "application/json")
        self.assertEqual(response.json()["error"]["code"], "server_error")

    def test_no_combination_of_units_and_pack_sizes_crashes(self):
        from django.db import transaction

        existing = {
            "piece item": self.watermelon,
            "gram item": self.coffee,
            "bottle item": StockItem.objects.create(
                business=self.business,
                name="Water bottle",
                unit=Unit.BOTTLE,
                unit_family="count",
                created_by=self.owner,
            ),
            "packed item": StockItem.objects.create(
                business=self.business,
                name="Packed",
                unit=Unit.PIECE,
                unit_family="count",
                pack_size_base_qty=12,
                created_by=self.owner,
            ),
        }
        imp = self.sheet()
        line_id = next(
            ln["line_id"] for ln in imp["draft"]["lines"] if ln["name_as_written"] == "Onion"
        )
        others = [ln["line_id"] for ln in imp["draft"]["lines"] if ln["line_id"] != line_id]
        units = [None, "piece", "pack", "packet", "can", "bottle", "kg", "g", "L", "ml", "box"]
        sizes = [None, "0", "1", "1000", "abc"]
        crashes = []
        n = 0
        targets = [("new", u) for u in Unit.values] + [("old", k) for k in existing]
        for kind, which in targets:
            for line_unit in units:
                for size in sizes:
                    n += 1
                    entry = {"line_id": line_id, "quantity": "3"}
                    if line_unit:
                        entry["unit"] = line_unit
                    if size is not None:
                        entry["pack_size_base_qty"] = size
                    if kind == "new":
                        entry.update(decision="new_item", new_item={"name": "Zed", "unit": which})
                    else:
                        entry.update(decision="item", stock_item_id=existing[which].id)
                    lines = [entry] + [{"line_id": i, "decision": "skip"} for i in others]
                    body = {
                        "idempotency_key": f"s-{n}",
                        "count_date": "2026-12-20",
                        "count_type": "opening",
                        "lines": lines,
                        "unit_words": NO_UNIT_ANSWERS,
                    }
                    sid = transaction.savepoint()
                    response = self.client.post(
                        f"{BASE}/{self.business.id}/stock-count-imports/{imp['id']}/confirm/",
                        body,
                        format="json",
                    )
                    transaction.savepoint_rollback(sid)
                    if response.status_code >= 500:
                        crashes.append((kind, which, line_unit, size))
        self.assertEqual(crashes[:15], [], f"{len(crashes)} of {n} combinations crashed")
