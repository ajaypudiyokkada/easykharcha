"""Every count form starts from the previous physical count; only wastage adjusts it."""

import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from businesses.models import Access, AccessRole
from counts.business_day import business_date_for
from counts.models import CountLine, CountLineState, CountType, OpeningSkip, StockCount
from purchases.models import Purchase, PurchaseLine
from stock.models import StockItem, Unit
from wastage.models import WastageEntry, WastageReason

# The count tests run on a frozen clock, so they pass at any time of day. 21:00 IST on 15 Dec 2026 is the
# default; a test class can set NOW, and EK_TEST_NOW (an ISO time with an offset) overrides it for a run.
EVENING_IST = datetime(2026, 12, 15, 15, 30, tzinfo=UTC)
JUST_AFTER_MIDNIGHT_IST = datetime(2026, 12, 15, 19, 0, tzinfo=UTC)  # 00:30 on the 16th


class CountChainTestBase(TestCase):
    NOW = EVENING_IST
    PINNED = False  # True: the class tests one specific time and ignores EK_TEST_NOW

    def setUp(self):
        override = os.environ.get("EK_TEST_NOW")
        now = datetime.fromisoformat(override) if override and not self.PINNED else self.NOW
        clock = mock.patch("django.utils.timezone.now", return_value=now)
        clock.start()
        self.addCleanup(clock.stop)
        self.owner = User.objects.create_user(
            mobile="9100009100", name="Jahidul", password="x-Pass-1"
        )
        self.business = create_business(user=self.owner, name="Wings", business_type="restaurant")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}"
        self.flour = self.item("Flour")
        self.milk = self.item("Milk", Unit.ML, "volume")
        self.eggs = self.item("Eggs", Unit.PIECE, "count")
        self.salt = self.item("Salt")
        self._days = 0

    def item(self, name, unit=Unit.G, family="weight"):
        return StockItem.objects.create(
            business=self.business, name=name, unit=unit, unit_family=family, created_by=self.owner
        )

    def count(self, kind, hours_ago, quantities, source="manual", skipped=(), today=False):
        self._days += 1
        # Dated by the business day (which starts at 05:00), never the calendar date, so the helper
        # means the same thing at 21:00 and at 00:30.
        date = business_date_for(self.business) - timedelta(days=0 if today else self._days)
        count = StockCount.objects.create(
            business=self.business,
            count_type=kind,
            business_date=date,
            counted_by=self.owner,
            deadline_at=timezone.now(),
            source=source,
        )
        StockCount.objects.filter(id=count.id).update(
            submitted_at=timezone.now() - timedelta(hours=hours_ago)
        )
        count.refresh_from_db()
        for stock_item, qty in quantities.items():
            CountLine.objects.create(
                count=count,
                stock_item=stock_item,
                counted_qty=Decimal(qty),
                state=CountLineState.COUNTED,
            )
        for stock_item in skipped:
            CountLine.objects.create(
                count=count, stock_item=stock_item, state=CountLineState.SKIPPED
            )
        return count

    def waste(self, stock_item, qty, hours_ago=0, deleted=False):
        entry = WastageEntry.objects.create(
            business=self.business,
            stock_item=stock_item,
            quantity=Decimal(qty),
            reason=WastageReason.values[0],
            recorded_by=self.owner,
            is_deleted=deleted,
        )
        WastageEntry.objects.filter(id=entry.id).update(
            recorded_at=timezone.now() - timedelta(hours=hours_ago)
        )

    def buy(self, stock_item, qty, hours_ago=0):
        purchase = Purchase.objects.create(
            business=self.business,
            purchase_date_time=timezone.now() - timedelta(hours=hours_ago),
            total_amount=Decimal("10"),
            recorded_by=self.owner,
        )
        PurchaseLine.objects.create(
            purchase=purchase,
            stock_item=stock_item,
            quantity=Decimal(qty),
            unit_price=Decimal("1"),
            line_total=Decimal("10"),
        )

    def form(self, kind="opening", api=None):
        response = (api or self.api).get(f"{self.base}/counts/form/?type={kind}")
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        return body, {i["name"]: i for i in body["items"]}


class PrefillTests(CountChainTestBase):
    def test_opening_starts_from_the_last_closing_minus_wastage_only(self):
        self.count(CountType.CLOSING, 10, {self.flour: "10000", self.milk: "4000"})
        self.waste(self.flour, "160", hours_ago=2)
        self.waste(self.milk, "500", hours_ago=20)  # before the closing: already in its count
        self.buy(self.flour, "5000", hours_ago=1)  # purchases never appear in the form
        body, items = self.form()
        self.assertEqual(items["Flour"]["prefill_qty"], "9840")
        self.assertEqual(items["Flour"]["prefill_wastage"], "160")
        self.assertEqual(items["Milk"]["prefill_qty"], "4000")
        self.assertIsNone(items["Milk"]["prefill_wastage"])
        source = items["Flour"]["prefill_source"]
        self.assertEqual((source["count_type"], source["counted_by_name"]), ("closing", "Jahidul"))
        self.assertEqual(body["prefill"]["source_type"], "closing")

    def test_closing_starts_from_todays_opening_minus_wastage(self):
        self.count(CountType.CLOSING, 30, {self.flour: "9000"})
        opening = self.count(
            CountType.OPENING, 5, {self.flour: "8000", self.milk: "300"}, today=True
        )
        self.waste(self.flour, "250", hours_ago=1)
        self.buy(self.milk, "700", hours_ago=2)
        body, items = self.form("closing")
        self.assertEqual(
            items["Flour"]["prefill_qty"], "7750"
        )  # today's opening, not yesterday's closing
        self.assertEqual(items["Milk"]["prefill_qty"], "300")
        self.assertEqual(body["prefill"]["source_count_id"], opening.id)
        self.assertEqual(body["prefill"]["source_type"], "opening")

    def test_closing_with_the_opening_skipped_starts_from_the_last_closing(self):
        closing = self.count(CountType.CLOSING, 30, {self.flour: "9000"})
        OpeningSkip.objects.create(
            business=self.business,
            business_date=business_date_for(self.business),
            skipped_by=self.owner,
        )
        body, items = self.form("closing")
        self.assertEqual(items["Flour"]["prefill_qty"], "9000")
        self.assertEqual(body["prefill"]["source_count_id"], closing.id)

    def test_an_item_the_source_count_skipped_falls_back_to_its_latest_count(self):
        self.count(CountType.OPENING, 40, {self.milk: "84"}, source="imported")
        self.count(CountType.CLOSING, 10, {self.flour: "5000"}, skipped=[self.milk])
        self.waste(self.milk, "4", hours_ago=30)  # after the import, so taken off
        self.waste(self.milk, "9", hours_ago=50)  # before it: ignored
        _, items = self.form()
        self.assertEqual(items["Milk"]["prefill_qty"], "80")
        self.assertEqual(items["Milk"]["prefill_source"]["count_type"], "opening")
        self.assertEqual(items["Flour"]["prefill_qty"], "5000")

    def test_an_item_never_counted_is_blank_not_zero(self):
        self.count(CountType.CLOSING, 10, {self.flour: "100"})
        _, items = self.form()
        self.assertIsNone(items["Salt"]["prefill_qty"])
        self.assertIsNone(items["Salt"]["prefill_source"])

    def test_wastage_never_takes_a_row_below_zero_and_deleted_wastage_is_ignored(self):
        self.count(CountType.CLOSING, 10, {self.flour: "100", self.milk: "100"})
        self.waste(self.flour, "800", hours_ago=1)
        self.waste(self.milk, "50", hours_ago=1, deleted=True)
        _, items = self.form()
        self.assertEqual(items["Flour"]["prefill_qty"], "0")
        self.assertEqual(items["Milk"]["prefill_qty"], "100")
        self.assertIsNone(items["Milk"]["prefill_wastage"])

    def test_nothing_counted_ever_means_no_prefill(self):
        body, items = self.form()
        self.assertIsNone(body["prefill"])
        self.assertIsNone(items["Flour"]["prefill_qty"])

    def test_everyone_who_can_count_gets_the_prefill(self):
        self.count(CountType.CLOSING, 10, {self.flour: "1000"})
        helper = User.objects.create_user(mobile="9100009101", name="H", password="x-Pass-1")
        Access.objects.create(user=helper, business=self.business, role=AccessRole.HELPER)
        staff = APIClient()
        staff.force_authenticate(helper)
        body, items = self.form(api=staff)
        self.assertEqual(items["Flour"]["prefill_qty"], "1000")
        self.assertIsNone(
            items["Flour"].get("last_qty")
        )  # the "last:" hint is still reviewers' only


class SavingTests(CountChainTestBase):
    def save(self, rows, key="k1", **extra):
        lines = []
        for stock_item, entry in rows.items():
            if entry is None:
                lines.append({"stock_item": stock_item.id, "state": "skipped", "counted_qty": None})
            else:
                qty, prefilled = entry
                lines.append(
                    {
                        "stock_item": stock_item.id,
                        "state": "counted",
                        "counted_qty": qty,
                        "prefilled": prefilled,
                    }
                )
        return self.api.post(
            f"{self.base}/counts/",
            {"type": "opening", "idempotency_key": key, "lines": lines, **extra},
            format="json",
        )

    def test_an_untouched_row_is_saved_prefilled_and_a_blank_row_is_skipped_never_zero(self):
        self.count(CountType.CLOSING, 10, {self.flour: "1000", self.milk: "500", self.eggs: "30"})
        response = self.save(
            {
                self.flour: ("1000", True),
                self.milk: ("450", False),
                self.eggs: None,
                self.salt: None,
            }
        )
        self.assertEqual(response.status_code, 201, response.content)
        lines = {
            line.stock_item.name: line
            for line in StockCount.objects.get(id=response.json()["id"]).lines.all()
        }
        self.assertEqual((lines["Flour"].state, lines["Flour"].prefilled), ("counted", True))
        self.assertEqual((lines["Milk"].state, lines["Milk"].prefilled), ("counted", False))
        self.assertEqual(lines["Eggs"].state, "skipped")
        self.assertIsNone(lines["Eggs"].counted_qty)

    def test_the_flag_is_ignored_when_the_value_was_changed(self):
        self.count(
            CountType.CLOSING,
            10,
            {self.flour: "1000", self.milk: "1", self.eggs: "1", self.salt: "1"},
        )
        response = self.save(
            {
                self.flour: ("900", True),
                self.milk: ("1", True),
                self.eggs: ("1", True),
                self.salt: ("1", True),
            }
        )
        self.assertEqual(response.status_code, 201, response.content)
        flour = CountLine.objects.get(count_id=response.json()["id"], stock_item=self.flour)
        self.assertFalse(flour.prefilled)

    def test_an_untouched_row_never_asks_for_confirmation(self):
        # 600 kg is over the 500 kg limit that makes a typed value ask.
        self.count(
            CountType.CLOSING,
            10,
            {self.flour: "600000", self.milk: "1", self.eggs: "1", self.salt: "1"},
        )
        rows = {
            self.flour: ("600000", True),
            self.milk: ("1", True),
            self.eggs: ("1", True),
            self.salt: ("1", True),
        }
        self.assertEqual(self.save(rows).status_code, 201)

    def test_the_gap_says_not_recounted_and_highlights_unchanged_used_items(self):
        from counts.gap import lines_with_gap
        from sales.models import Sale
        from stock.models import RecipeStatus, SellItem, SellItemIngredient

        self.count(CountType.CLOSING, 30, {self.flour: "1000", self.milk: "500"})
        dish = SellItem.objects.create(
            business=self.business,
            name="Naan",
            selling_price=Decimal("30"),
            recipe_status=RecipeStatus.CONFIRMED,
            created_by=self.owner,
        )
        SellItemIngredient.objects.create(
            sell_item=dish, stock_item=self.flour, quantity=Decimal("50")
        )
        SellItemIngredient.objects.create(
            sell_item=dish, stock_item=self.milk, quantity=Decimal("10")
        )
        bill = Sale.objects.create(
            business=self.business,
            sell_item=dish,
            business_date=timezone.localdate(timezone.now() - timedelta(hours=5)),
            quantity=Decimal("4"),
            amount=Decimal("120"),
            recorded_by=self.owner,
            source="invoice",
        )
        Sale.objects.filter(id=bill.id).update(created_at=timezone.now() - timedelta(hours=5))
        response = self.api.post(
            f"{self.base}/counts/",
            {
                "type": "opening",
                "idempotency_key": "gap-1",
                "lines": [
                    {
                        "stock_item": self.flour.id,
                        "state": "counted",
                        "counted_qty": "1000",
                        "prefilled": True,
                    },
                    {
                        "stock_item": self.milk.id,
                        "state": "counted",
                        "counted_qty": "300",
                        "prefilled": False,
                    },
                    {"stock_item": self.eggs.id, "state": "skipped"},
                    {"stock_item": self.salt.id, "state": "skipped"},
                ],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        rows = {
            r["stock_item_name"]: r
            for r in lines_with_gap(self.business, StockCount.objects.get(id=response.json()["id"]))
        }
        self.assertTrue(rows["Flour"]["not_recounted"])
        self.assertFalse(rows["Milk"]["not_recounted"])
        self.assertEqual(
            rows["Flour"]["previous_counted_qty"], Decimal("1000")
        )  # counted in the gap as normal
        self.assertTrue(rows["Flour"]["used_but_unchanged"])
        self.assertFalse(rows["Milk"]["used_but_unchanged"])
