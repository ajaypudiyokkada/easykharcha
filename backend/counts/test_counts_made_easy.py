"""Counts made easy: daily vs weekly lists (C1), shelves (C2), only what moved (C3), spot checks (C4).
Run with: python manage.py test counts.test_counts_made_easy"""

import random
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest import mock
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from counts import spot
from counts.models import CountLine, CountLineState, CountType, SpotCheck, StockCount
from counts.spot_report import spot_rows
from counts.test_opening_prefill import EVENING_IST
from purchases.models import Purchase, PurchaseLine
from sales.models import Sale, SaleSource
from stock.count_lists import suggest_daily_items
from stock.models import (
    CountFrequency,
    RecipeStatus,
    SellItem,
    SellItemIngredient,
    StockItem,
)
from stock.storage_areas import assign_missing_areas, guess_area_name
from wastage.models import WastageEntry

IST = ZoneInfo("Asia/Kolkata")
NAMES = ["Chicken", "Milk", "Coke can", "Flour", "Paneer", "Rice"]


class CountBase(TestCase):
    # The clock is frozen (21:00 IST on 15 Dec 2026 unless a class sets NOW), so these tests give the
    # same answer at any time of day and across midnight, where the business day and the calendar
    # date differ.
    NOW = EVENING_IST

    def setUp(self):
        clock = mock.patch("django.utils.timezone.now", return_value=self.NOW)
        self.now = clock.start()
        self.addCleanup(clock.stop)
        cache.clear()
        self.owner = User.objects.create_user(mobile="9100009700", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Cafe", business_type="cafe")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"
        self.items = {}
        for name in NAMES:
            unit, family = ("can", "count") if "can" in name else ("g", "weight")
            self.items[name] = StockItem.objects.create(
                business=self.business,
                name=name,
                unit=unit,
                unit_family=family,
                created_by=self.owner,
                usual_price=Decimal("1"),
            )
        # Chicken, Milk and Coke are on the daily list; the rest are weekly.
        StockItem.objects.update(count_frequency=CountFrequency.WEEKLY)
        for name in ("Chicken", "Milk", "Coke can"):
            StockItem.objects.filter(id=self.items[name].id).update(
                count_frequency=CountFrequency.DAILY
            )
        self.settings = self.business.settings
        # These tests are about the short daily list; "full" (the default) has its own tests.
        self.settings.count_mode = "short"
        self.settings.save(update_fields=["count_mode"])

    def set_weekly_day(self, today: bool):
        weekday = timezone.localdate().weekday()
        self.settings.weekly_count_day = weekday if today else (weekday + 1) % 7
        self.settings.save(update_fields=["weekly_count_day"])

    def form(self, kind="opening"):
        res = self.api.get(f"{self.base}counts/form/?type={kind}")
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def lines(self, names, qty="5", prefilled=False):
        return [
            {
                "stock_item": self.items[n].id,
                "counted_qty": qty,
                "state": "counted",
                "prefilled": prefilled,
            }
            for n in names
        ]

    def post_count(self, names, kind="opening", list_kind="daily", **extra):
        return self.api.post(
            f"{self.base}counts/",
            {"type": kind, "list": list_kind, "lines": self.lines(names), **extra},
            format="json",
        )

    def physical(self, name, qty, when, kind=CountType.CLOSING):
        self._days = getattr(self, "_days", 0) + 1
        count = StockCount.objects.create(
            business=self.business,
            count_type=kind,
            business_date=timezone.localdate() - timedelta(days=self._days),
            counted_by=self.owner,
            deadline_at=when,
        )
        StockCount.objects.filter(id=count.id).update(submitted_at=when)
        CountLine.objects.create(
            count=count,
            stock_item=self.items[name],
            counted_qty=Decimal(qty),
            state=CountLineState.COUNTED,
        )
        return count


class DailyWeeklyTests(CountBase):
    def test_an_ordinary_day_lists_the_daily_items_and_the_weekly_day_lists_all(self):
        self.set_weekly_day(today=False)
        info = self.form()["list"]
        self.assertEqual((info["weekly_day"], info["default"]), (False, "daily"))
        self.assertEqual((info["daily_count"], info["full_count"]), (3, 6))
        self.assertEqual(info["daily_minutes"], 1)
        self.set_weekly_day(today=True)
        info = self.form()["list"]
        self.assertEqual((info["weekly_day"], info["default"]), (True, "full"))
        self.assertEqual(
            info["weekly_day_label"],
            ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][timezone.localdate().weekday()],
        )

    def test_a_daily_count_covers_only_the_daily_items_and_the_toggle_switches_to_all(self):
        self.set_weekly_day(today=False)
        res = self.post_count(["Chicken", "Milk"], list_kind="daily")
        self.assertEqual(res.status_code, 422)  # Coke can is on the daily list too
        res = self.post_count(["Chicken", "Milk", "Coke can"], list_kind="daily")
        self.assertEqual(res.status_code, 201, res.content)
        count = StockCount.objects.get(id=res.json()["id"])
        self.assertEqual(count.lines.count(), 3)
        # The full list needs every item.
        self.assertEqual(
            self.post_count(
                NAMES[:3], kind="closing", list_kind="full", close_early=True
            ).status_code,
            422,
        )
        res = self.post_count(NAMES, kind="closing", list_kind="full", close_early=True)
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(StockCount.objects.get(id=res.json()["id"]).lines.count(), 6)

    def test_an_item_not_on_the_list_gets_no_line_and_keeps_its_last_count(self):
        self.set_weekly_day(today=False)
        self.physical("Flour", "500", timezone.now() - timedelta(days=2))
        res = self.post_count(["Chicken", "Milk", "Coke can"], list_kind="daily")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertFalse(
            CountLine.objects.filter(
                count_id=res.json()["id"], stock_item=self.items["Flour"]
            ).exists()
        )
        rows = {r["name"]: r for r in self.api.get(f"{self.base}stock-items/").json()}
        self.assertEqual(Decimal(rows["Flour"]["stock_on_hand"]), Decimal("500"))
        self.assertEqual(rows["Flour"]["on_hand_basis"], "counted")

    def test_the_picker_marks_exactly_the_items_chosen_and_ek_only_suggests(self):
        res = self.api.post(
            f"{self.base}stock-items/count-frequency/",
            {"daily_ids": [self.items["Rice"].id, self.items["Flour"].id]},
            format="json",
        )
        self.assertEqual(res.json(), {"daily": 2})
        daily = set(
            StockItem.objects.filter(count_frequency="daily").values_list("name", flat=True)
        )
        self.assertEqual(daily, {"Rice", "Flour"})
        # EK's suggestion saves nothing: six items and little history, so it suggests all six.
        res = self.api.get(f"{self.base}stock-items/count-frequency/")
        self.assertEqual(len(res.json()["suggested_ids"]), 6)
        self.assertEqual(StockItem.objects.filter(count_frequency="daily").count(), 2)

    def test_a_big_business_gets_about_twelve_daily_items_with_the_valuable_ones_first(self):
        for n in range(40):
            StockItem.objects.create(
                business=self.business,
                name=f"Extra {n}",
                unit="g",
                unit_family="weight",
                created_by=self.owner,
                usual_price=Decimal(n),
            )
            self.physical_for(f"Extra {n}", 100)
        picked = suggest_daily_items(self.business)
        daily = StockItem.objects.filter(id__in=picked)
        self.assertTrue(10 <= daily.count() <= 15, daily.count())
        names = set(daily.values_list("name", flat=True))
        self.assertIn("Extra 39", names)
        self.assertNotIn("Extra 1", names)

    def physical_for(self, name, qty):
        item = StockItem.objects.get(business=self.business, name=name)
        count = (
            StockCount.objects.create(
                business=self.business,
                count_type=CountType.CLOSING,
                business_date=timezone.localdate() - timedelta(days=9),
                counted_by=self.owner,
                deadline_at=timezone.now(),
            )
            if not hasattr(self, "_big_count")
            else self._big_count
        )
        self._big_count = count
        CountLine.objects.create(
            count=count, stock_item=item, counted_qty=Decimal(qty), state="counted"
        )


class ShelfTests(CountBase):
    def test_items_are_guessed_onto_shelves_and_the_form_lists_the_shelves_in_order(self):
        self.assertEqual(
            [guess_area_name(n) for n in ("Chicken", "Milk", "Coke can", "Flour", "Eggs")],
            ["Freezer", "Fridge", "Drinks counter", "Dry store", "Fridge"],
        )
        assign_missing_areas(self.business)
        form = self.form()
        self.assertEqual(
            [a["name"] for a in form["areas"]],
            ["Freezer", "Fridge", "Dry store", "Drinks counter", "Other"],
        )
        area_of = {
            i["name"]: next(a["name"] for a in form["areas"] if a["id"] == i["storage_area_id"])
            for i in form["items"]
        }
        self.assertEqual(area_of["Chicken"], "Freezer")
        self.assertEqual(area_of["Milk"], "Fridge")
        self.assertEqual(area_of["Coke can"], "Drinks counter")
        self.assertEqual(area_of["Flour"], "Dry store")

    def test_the_owner_reorders_renames_and_assigns_shelves(self):
        assign_missing_areas(self.business)
        areas = self.api.get(f"{self.base}storage-areas/").json()["areas"]
        ids = [a["id"] for a in areas]
        res = self.api.post(
            f"{self.base}storage-areas/order/", {"ids": list(reversed(ids))}, format="json"
        )
        self.assertEqual([a["id"] for a in res.json()["areas"]], list(reversed(ids)))
        self.assertEqual([a["name"] for a in self.form()["areas"]][0], "Other")
        res = self.api.post(f"{self.base}storage-areas/", {"name": "Walk-in"}, format="json")
        self.assertEqual(res.status_code, 201)
        walk = next(a for a in res.json()["areas"] if a["name"] == "Walk-in")
        res = self.api.post(
            f"{self.base}stock-items/storage-area/",
            {"ids": [self.items["Rice"].id, self.items["Flour"].id], "area": walk["id"]},
            format="json",
        )
        self.assertEqual(res.json()["moved"], 2)
        self.items["Rice"].refresh_from_db()
        self.assertEqual(self.items["Rice"].storage_area_id, walk["id"])
        res = self.api.patch(
            f"{self.base}storage-areas/{walk['id']}/", {"name": "Cold room"}, format="json"
        )
        self.assertIn("Cold room", [a["name"] for a in res.json()["areas"]])
        # A deleted shelf's items move to Other.
        self.api.delete(f"{self.base}storage-areas/{walk['id']}/")
        self.items["Rice"].refresh_from_db()
        self.assertEqual(self.items["Rice"].storage_area.name, "Other")

    def test_an_item_can_be_moved_from_its_stock_sheet(self):
        assign_missing_areas(self.business)
        fridge = self.business.storage_areas.get(name="Fridge")
        res = self.api.patch(
            f"{self.base}stock-items/{self.items['Rice'].id}/",
            {"storage_area": fridge.id, "count_frequency": "daily"},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(
            (res.json()["storage_area"], res.json()["count_frequency"]), (fridge.id, "daily")
        )


class MovedTests(CountBase):
    def test_sales_purchases_and_wastage_since_the_source_count_say_what_moved(self):
        since = timezone.now() - timedelta(days=1)
        for name in ("Chicken", "Milk", "Coke can", "Flour"):
            self.physical(name, "10", since)
        dish = SellItem.objects.create(
            business=self.business,
            name="Roll",
            selling_price=Decimal("100"),
            created_by=self.owner,
            recipe_status=RecipeStatus.CONFIRMED,
        )
        SellItemIngredient.objects.create(
            sell_item=dish, stock_item=self.items["Chicken"], quantity=Decimal("100")
        )
        sale = Sale.objects.create(
            business=self.business,
            sell_item=dish,
            business_date=timezone.localdate(),
            quantity=Decimal("14"),
            amount=Decimal("1400"),
            source=SaleSource.INVOICE,
            recorded_by=self.owner,
        )
        Sale.objects.filter(id=sale.id).update(created_at=timezone.now() - timedelta(hours=1))
        purchase = Purchase.objects.create(
            business=self.business,
            purchase_date_time=timezone.now() - timedelta(hours=2),
            total_amount=Decimal("0"),
            recorded_by=self.owner,
        )
        self.items["Coke can"].pack_size_base_qty = Decimal("24")
        self.items["Coke can"].save(update_fields=["pack_size_base_qty"])
        PurchaseLine.objects.create(
            purchase=purchase,
            stock_item=self.items["Coke can"],
            quantity=Decimal("48"),
            unit_price=Decimal("30"),
            line_total=Decimal("1440"),
        )
        entry = WastageEntry.objects.create(
            business=self.business,
            stock_item=self.items["Milk"],
            quantity=Decimal("500"),
            recorded_by=self.owner,
            reason="spoiled",
        )
        WastageEntry.objects.filter(id=entry.id).update(
            recorded_at=timezone.now() - timedelta(hours=3)
        )
        moved = {i["name"]: i["moved"] for i in self.form()["items"]}
        self.assertEqual(moved["Chicken"]["reason"], "Sold 14 plates")
        self.assertEqual(moved["Coke can"]["reason"], "Bought 2 packs")
        self.assertEqual(moved["Milk"]["reason"], "Wasted 500 g")
        self.assertIsNone(moved["Flour"])  # nothing happened: same as before
        # An item that was never counted has nothing to carry forward.
        self.assertEqual(moved["Rice"]["reason"], "Not counted yet")

    def test_a_sale_and_a_purchase_together_read_as_one_reason(self):
        since = timezone.now() - timedelta(days=1)
        self.physical("Chicken", "10", since)
        dish = SellItem.objects.create(
            business=self.business,
            name="Roll",
            selling_price=Decimal("100"),
            created_by=self.owner,
            recipe_status=RecipeStatus.CONFIRMED,
        )
        SellItemIngredient.objects.create(
            sell_item=dish, stock_item=self.items["Chicken"], quantity=Decimal("100")
        )
        sale = Sale.objects.create(
            business=self.business,
            sell_item=dish,
            business_date=timezone.localdate(),
            quantity=Decimal("6"),
            amount=Decimal("600"),
            source=SaleSource.INVOICE,
            recorded_by=self.owner,
        )
        Sale.objects.filter(id=sale.id).update(created_at=timezone.now() - timedelta(hours=1))
        purchase = Purchase.objects.create(
            business=self.business,
            purchase_date_time=timezone.now() - timedelta(hours=2),
            total_amount=Decimal("0"),
            recorded_by=self.owner,
        )
        PurchaseLine.objects.create(
            purchase=purchase,
            stock_item=self.items["Chicken"],
            quantity=Decimal("2000"),
            unit_price=Decimal("1"),
            line_total=Decimal("2000"),
        )
        reason = {i["name"]: i["moved"] for i in self.form()["items"]}["Chicken"]["reason"]
        self.assertEqual(reason, "Sold 6 · bought 2 kg")

    def test_same_as_before_rows_save_as_prefilled(self):
        self.set_weekly_day(today=False)
        for name in ("Chicken", "Milk", "Coke can"):
            self.physical(name, "10", timezone.now() - timedelta(days=1))
        form = {i["name"]: i for i in self.form()["items"]}
        self.assertEqual(form["Milk"]["prefill_qty"], "10")
        res = self.api.post(
            f"{self.base}counts/",
            {
                "type": "opening",
                "list": "daily",
                "lines": [
                    {
                        "stock_item": form[n]["id"],
                        "counted_qty": form[n]["prefill_qty"],
                        "state": "counted",
                        "prefilled": True,
                    }
                    for n in ("Chicken", "Milk", "Coke can")
                ],
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(
            CountLine.objects.filter(count_id=res.json()["id"], prefilled=True).count(), 3
        )


class SpotCheckTests(CountBase):
    """The cases near closing time and after midnight are in SpotCheckClockTests."""

    def open_day(self):
        """Today's opening done and a bill rung up, so a spot check can come due."""
        self.set_weekly_day(today=False)
        self.assertEqual(
            self.post_count(["Chicken", "Milk", "Coke can"], list_kind="daily").status_code, 201
        )
        dish = SellItem.objects.create(
            business=self.business,
            name="Roll",
            selling_price=Decimal("100"),
            created_by=self.owner,
        )
        sale = Sale.objects.create(
            business=self.business,
            sell_item=dish,
            business_date=timezone.localdate(),
            quantity=Decimal("1"),
            amount=Decimal("100"),
            source=SaleSource.INVOICE,
            recorded_by=self.owner,
        )
        Sale.objects.filter(id=sale.id).update(created_at=timezone.now() - timedelta(hours=5))
        # Make closing late in the day so the check has not expired.
        self.settings.closing_count_hour = 23
        self.settings.save(update_fields=["closing_count_hour"])

    def test_the_pick_is_deterministic_weighted_and_never_the_same_twice_in_a_row(self):
        date = timezone.localdate()
        weights = {i.id: 1.0 for i in StockItem.objects.filter(business=self.business)}
        heavy = self.items["Rice"].id
        StockItem.objects.filter(id=heavy).update(count_frequency=CountFrequency.DAILY)
        weights[heavy] = 500.0
        first = spot.pick_items(
            self.business, date, 1, count=3, rng=random.Random(7), weights=weights
        )
        again = spot.pick_items(
            self.business, date, 1, count=3, rng=random.Random(7), weights=weights
        )
        self.assertEqual(first, again)
        self.assertEqual(len(set(first)), 3)
        self.assertIn(heavy, first)  # the heavily weighted item is picked
        SpotCheck.objects.create(
            business=self.business,
            business_date=date,
            number=1,
            item_ids=first,
            expires_at=timezone.now() + timedelta(hours=1),
        )
        second = spot.pick_items(
            self.business, date, 2, count=3, rng=random.Random(7), weights=weights
        )
        self.assertFalse(set(second) & set(first))

    def test_a_check_is_not_due_before_the_first_sale_nor_before_its_delay(self):
        self.set_weekly_day(today=False)
        self.post_count(["Chicken", "Milk", "Coke can"], list_kind="daily")
        self.settings.closing_count_hour = 23
        self.settings.save(update_fields=["closing_count_hour"])
        self.assertIsNone(self.api.get(f"{self.base}counts/spot/").json()["check"])  # no sale yet
        dish = SellItem.objects.create(
            business=self.business,
            name="Roll",
            selling_price=Decimal("100"),
            created_by=self.owner,
        )
        sale = Sale.objects.create(
            business=self.business,
            sell_item=dish,
            business_date=timezone.localdate(),
            quantity=Decimal("1"),
            amount=Decimal("100"),
            source=SaleSource.INVOICE,
            recorded_by=self.owner,
        )
        Sale.objects.filter(id=sale.id).update(created_at=timezone.now() - timedelta(minutes=2))
        self.assertIsNone(self.api.get(f"{self.base}counts/spot/").json()["check"])  # too soon
        Sale.objects.filter(id=sale.id).update(created_at=timezone.now() - timedelta(hours=4))
        self.assertIsNotNone(self.api.get(f"{self.base}counts/spot/").json()["check"])

    def test_it_can_be_switched_off_and_counts_per_day_are_limited(self):
        self.open_day()
        self.settings.spot_checks_enabled = False
        self.settings.save(update_fields=["spot_checks_enabled"])
        body = self.api.get(f"{self.base}counts/spot/").json()
        self.assertEqual((body["enabled"], body["check"]), (False, None))
        self.settings.spot_checks_enabled = True
        self.settings.save(update_fields=["spot_checks_enabled"])
        check = self.api.get(f"{self.base}counts/spot/").json()["check"]
        self.assertEqual(len(check["items"]), 4)
        self.api.post(
            f"{self.base}counts/spot/",
            {
                "check_id": check["id"],
                "lines": [
                    {"stock_item": i["id"], "counted_qty": "3", "state": "counted"}
                    for i in check["items"]
                ],
            },
            format="json",
        )
        again = self.api.get(f"{self.base}counts/spot/").json()
        self.assertIsNone(again["check"])  # one a day by default

    def test_a_spot_check_is_blind_updates_on_hand_but_not_the_next_prefill(self):
        self.open_day()
        # The opening just saved is today's; yesterday's closing is what tomorrow's form starts from.
        check = self.api.get(f"{self.base}counts/spot/").json()["check"]
        keys = set(check["items"][0])
        self.assertTrue({"prefill_qty", "last_qty", "moved"}.isdisjoint(keys), keys)
        target = check["items"][0]
        res = self.api.post(
            f"{self.base}counts/spot/",
            {
                "check_id": check["id"],
                "lines": [
                    {"stock_item": i["id"], "counted_qty": "77" if i["id"] == target["id"] else "1"}
                    for i in check["items"]
                ],
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        spot_count = StockCount.objects.get(id=res.json()["count_id"])
        self.assertEqual(spot_count.count_type, CountType.SPOT)
        rows = {r["id"]: r for r in self.api.get(f"{self.base}stock-items/").json()}
        self.assertEqual(Decimal(rows[target["id"]]["stock_on_hand"]), Decimal("77"))
        # A closing form still starts from today's opening (5), never from the spot count.
        form = {i["id"]: i for i in self.form("closing")["items"]}
        if target["id"] in form and form[target["id"]]["count_frequency"] == "daily":
            self.assertEqual(form[target["id"]]["prefill_qty"], "5")
        self.assertNotEqual(form[target["id"]]["prefill_qty"], "77")

    def test_a_spot_check_must_cover_its_items_and_cannot_be_done_twice(self):
        self.open_day()
        check = self.api.get(f"{self.base}counts/spot/").json()["check"]
        lines = [{"stock_item": i["id"], "counted_qty": "2"} for i in check["items"]]
        bad = self.api.post(
            f"{self.base}counts/spot/",
            {"check_id": check["id"], "lines": lines[:-1]},
            format="json",
        )
        self.assertEqual(bad.status_code, 400)
        ok = self.api.post(
            f"{self.base}counts/spot/", {"check_id": check["id"], "lines": lines}, format="json"
        )
        self.assertEqual(ok.status_code, 201, ok.content)
        again = self.api.post(
            f"{self.base}counts/spot/", {"check_id": check["id"], "lines": lines}, format="json"
        )
        self.assertEqual(again.status_code, 400)

    def test_the_report_shows_counted_against_expected_and_flags_big_differences(self):
        self.open_day()
        # Chicken was counted 5 at the opening; a spot check just after finds 50: expected 5.
        check = SpotCheck.objects.create(
            business=self.business,
            business_date=timezone.localdate(),
            number=1,
            item_ids=[self.items["Chicken"].id, self.items["Milk"].id],
            expires_at=timezone.now() + timedelta(hours=2),
        )
        res = self.api.post(
            f"{self.base}counts/spot/",
            {
                "check_id": check.id,
                "lines": [
                    {"stock_item": self.items["Chicken"].id, "counted_qty": "50"},
                    {"stock_item": self.items["Milk"].id, "counted_qty": "5"},
                ],
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        rows = {
            r["name"]: r
            for r in spot_rows(
                self.business,
                timezone.now() - timedelta(days=1),
                timezone.now() + timedelta(days=1),
            )
        }
        chicken, milk = rows["Chicken"], rows["Milk"]
        self.assertEqual(
            (
                Decimal(chicken["counted"]),
                Decimal(chicken["expected"]),
                Decimal(chicken["difference"]),
            ),
            (Decimal("50"), Decimal("5"), Decimal("45")),
        )
        self.assertTrue(chicken["big"])
        self.assertFalse(milk["big"])
        self.assertEqual(chicken["by"], "O")
        summary = self.api.get(f"{self.base}reports/summary/?period=7d").json()
        self.assertEqual(len(summary["spot_checks"]), 2)


class SpotCheckClockTests(CountBase):
    """When a spot check is due, expired or missing, around closing time and across midnight.
    Closing is at 23:00 and the business day starts at 05:00 (so 00:30 on the 16th is still the 15th)."""

    NOW = datetime(2026, 12, 15, 9, 0, tzinfo=IST)

    def setUp(self):
        delay = mock.patch.object(spot, "delay_minutes", return_value=10)
        delay.start()
        self.addCleanup(delay.stop)
        super().setUp()
        self.assertEqual(self.business.timezone, "Asia/Kolkata")
        self.settings.closing_count_hour = 23
        self.settings.save(update_fields=["closing_count_hour"])
        self.dish = SellItem.objects.create(
            business=self.business, name="Roll", selling_price=Decimal("100"), created_by=self.owner
        )

    def at(self, day, hour, minute=0):
        self.now.return_value = datetime(2026, 12, day, hour, minute, tzinfo=IST)

    def open_the_day(self, day, hour, minute=0):
        self.at(day, hour, minute)
        self.set_weekly_day(today=False)
        self.assertEqual(
            self.post_count(["Chicken", "Milk", "Coke can"], list_kind="daily").status_code, 201
        )

    def bill(self, day, hour, minute):
        """A bill rung up at that time (the sale's own date is the calendar date it was made on)."""
        made = datetime(2026, 12, day, hour, minute, tzinfo=IST)
        sale = Sale.objects.create(
            business=self.business,
            sell_item=self.dish,
            business_date=date(2026, 12, day),
            quantity=Decimal("1"),
            amount=Decimal("100"),
            source=SaleSource.INVOICE,
            recorded_by=self.owner,
        )
        Sale.objects.filter(id=sale.id).update(created_at=made)

    def check(self):
        return self.api.get(f"{self.base}counts/spot/").json()["check"]

    def test_due_just_before_closing_and_it_expires_at_closing_time(self):
        self.open_the_day(15, 9)
        self.bill(15, 22, 40)
        self.at(15, 22, 59)
        due = self.check()
        self.assertIsNotNone(due)
        self.assertEqual(
            datetime.fromisoformat(due["expires_at"]), datetime(2026, 12, 15, 23, 0, tzinfo=IST)
        )

    def test_after_closing_time_nothing_is_due_and_an_old_check_is_gone(self):
        self.open_the_day(15, 9)
        self.bill(15, 22, 40)
        self.at(15, 22, 59)
        self.assertIsNotNone(self.check())
        self.at(15, 23, 30)
        self.assertIsNone(self.check())

    def test_a_sale_ten_minutes_before_closing_does_not_make_one_due_after_closing(self):
        self.open_the_day(15, 9)
        self.bill(15, 22, 50)
        self.at(15, 23, 30)
        self.assertIsNone(self.check())

    def test_after_midnight_it_is_still_the_same_business_day_so_still_expired(self):
        self.open_the_day(15, 9)
        self.bill(15, 22, 40)
        for hour, minute in ((0, 30), (4, 50)):
            self.at(16, hour, minute)
            self.assertIsNone(self.check(), (hour, minute))

    def test_a_check_is_still_due_after_midnight_for_a_closing_time_after_midnight(self):
        self.settings.closing_count_hour = 1  # closes at 01:00 on the next calendar day
        self.settings.save(update_fields=["closing_count_hour"])
        self.open_the_day(15, 9)
        self.bill(15, 22, 50)
        self.at(15, 23, 30)
        self.assertIsNotNone(
            self.check()
        )  # was wrongly "expired" all day: 01:00 on the 15th is past
        self.at(16, 0, 30)
        self.assertIsNotNone(self.check())
        self.at(16, 1, 30)
        self.assertIsNone(self.check())

    def test_the_next_business_day_starts_clean_at_five(self):
        self.open_the_day(15, 9)
        self.bill(15, 22, 40)
        # 05:10 on the 16th: a new business day. Its opening is not done yet, so nothing is due.
        self.at(16, 5, 10)
        self.assertIsNone(self.check())
        self.open_the_day(16, 5, 20)
        self.at(16, 5, 40)
        self.assertIsNone(self.check())  # nothing sold yet today: yesterday's bill does not count
        self.bill(16, 5, 25)
        due = self.check()
        self.assertIsNotNone(due)
        self.assertEqual(SpotCheck.objects.get(id=due["id"]).business_date, date(2026, 12, 16))

    def test_a_bill_before_the_day_began_does_not_start_todays_clock(self):
        # 02:00 on the 16th belongs to the 15th's business day.
        self.open_the_day(16, 5, 20)
        self.bill(16, 2, 0)
        self.at(16, 5, 40)
        self.assertIsNone(self.check())
