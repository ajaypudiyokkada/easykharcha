"""Big-drop check, Fix a number, closing timing, and the owner-side expected stock."""

from datetime import datetime, time, timedelta
from decimal import Decimal
from unittest import mock
from zoneinfo import ZoneInfo

from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.models import Access, AccessRole
from counts.business_day import business_date_for
from counts.gap import lines_with_gap
from counts.models import CountLine, CountLineEdit, CountType, StockCount
from counts.today_status import deadline_at_for
from sales.models import Sale
from stock.low_stock import estimated_stock_now
from stock.models import RecipeStatus, SellItem, SellItemIngredient

from .test_opening_prefill import JUST_AFTER_MIDNIGHT_IST, CountChainTestBase


class BigDropTests(CountChainTestBase):
    def setUp(self):
        super().setUp()
        self.items = [self.item(f"Item {i}") for i in range(12)]

    def save(self, quantities, **extra):
        lines = [
            {"stock_item": item.id, "state": "counted", "counted_qty": qty}
            for item, qty in quantities.items()
        ]
        return self.api.post(
            f"{self.base}/counts/",
            {"type": "opening", "idempotency_key": "drop-1", "lines": lines, **extra},
            format="json",
        )

    def everything(self, qty="100", **overrides):
        rows = {item: qty for item in self.items}
        for item in [self.flour, self.milk, self.eggs, self.salt]:
            rows[item] = "0"
        rows.update(overrides)
        return rows

    def previous(self, qty="100"):
        self.count(CountType.CLOSING, 10, {item: qty for item in self.items})

    def test_ten_items_dropping_to_zero_ask_first(self):
        self.previous()
        rows = self.everything()
        for item in self.items[:10]:
            rows[item] = "0"
        response = self.save(rows)
        self.assertEqual(response.status_code, 409, response.content)
        body = response.json()
        self.assertEqual(body["error"]["code"], "needs_confirmation")
        self.assertEqual(len(body["item_ids"]), 10)
        self.assertEqual(set(body["drop_item_ids"]), {i.id for i in self.items[:10]})

    def test_confirming_clears_it(self):
        self.previous()
        rows = self.everything()
        for item in self.items[:10]:
            rows[item] = "0"
        ids = [i.id for i in self.items[:10]]
        self.assertEqual(self.save(rows, confirm_ids=ids).status_code, 201)

    def test_losing_more_than_eighty_percent_counts_as_a_drop(self):
        self.previous()
        rows = self.everything()
        for item in self.items[:5]:
            rows[item] = "10"  # 90% gone
        self.assertEqual(self.save(rows).status_code, 409)
        rows = self.everything()
        for item in self.items[:5]:
            rows[item] = "30"  # 70% gone: a normal busy day
        self.assertEqual(self.save(rows).status_code, 201)

    def test_items_whose_previous_value_was_zero_are_exempt(self):
        self.previous(qty="0")
        self.assertEqual(self.save(self.everything(qty="0")).status_code, 201)

    def test_the_first_ever_count_is_exempt(self):
        # Nothing counted before: no pre-fill, so no drop to speak of.
        self.assertEqual(self.save(self.everything(qty="0")).status_code, 201)

    def test_a_few_items_at_zero_do_not_ask(self):
        self.previous()
        rows = self.everything()
        rows[self.items[0]] = "0"
        self.assertEqual(self.save(rows).status_code, 201)


class FixANumberTests(CountChainTestBase):
    def setUp(self):
        super().setUp()
        self.today = self.count(
            CountType.OPENING, 1, {self.flour: "1000", self.milk: "500"}, today=True
        )

    def url(self, count=None):
        return f"{self.base}/counts/{(count or self.today).id}/lines/"

    def fix(self, qty, api=None, count=None, **extra):
        return (api or self.api).patch(
            self.url(count),
            {"lines": [{"stock_item": self.flour.id, "counted_qty": qty}], **extra},
            format="json",
        )

    def test_a_fix_changes_the_line_and_writes_an_audit_row(self):
        response = self.fix("1200")
        self.assertEqual(response.status_code, 200, response.content)
        line = CountLine.objects.get(count=self.today, stock_item=self.flour)
        self.assertEqual(line.counted_qty, Decimal("1200"))
        edit = CountLineEdit.objects.get()
        self.assertEqual(
            (edit.old_qty, edit.new_qty, edit.edited_by),
            (Decimal("1000"), Decimal("1200"), self.owner),
        )

    def test_the_same_unusual_value_check_runs(self):
        response = self.fix("600000")  # 600 kg
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()["error"]["code"], "needs_confirmation")
        self.assertFalse(CountLineEdit.objects.exists())
        self.assertEqual(self.fix("600000", confirm_ids=[self.flour.id]).status_code, 200)

    def test_the_big_drop_check_runs_for_edited_lines(self):
        items = [self.item(f"X{i}") for i in range(6)]
        today2 = self.count(CountType.CLOSING, 0, {i: "100" for i in items}, today=True)
        response = self.api.patch(
            self.url(today2),
            {"lines": [{"stock_item": i.id, "counted_qty": "0"} for i in items]},
            format="json",
        )
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(len(response.json()["drop_item_ids"]), 6)

    def test_a_past_day_cannot_be_fixed(self):
        old = self.count(CountType.CLOSING, 40, {self.flour: "10"})
        self.assertEqual(self.fix("20", count=old).status_code, 400)
        self.assertFalse(CountLineEdit.objects.exists())

    def test_only_the_owner_or_the_person_who_counted_can_fix(self):
        stranger = User.objects.create_user(mobile="9100012100", name="S", password="x-Pass-1")
        Access.objects.create(user=stranger, business=self.business, role=AccessRole.HELPER)
        other = APIClient()
        other.force_authenticate(stranger)
        self.assertEqual(self.fix("1100", api=other).status_code, 403)
        # The person who did the count may.
        StockCount.objects.filter(id=self.today.id).update(counted_by=stranger)
        self.assertEqual(self.fix("1100", api=other).status_code, 200)

    def test_get_lists_the_lines_for_the_sheet(self):
        body = self.api.get(self.url()).json()
        names = {row["name"]: row for row in body["lines"]}
        self.assertEqual(Decimal(names["Flour"]["counted_qty"]), Decimal("1000"))


class ClosingTimingTests(CountChainTestBase):
    def setUp(self):
        super().setUp()
        self.count(CountType.CLOSING, 30, {self.flour: "100"})  # not the first count
        self.count(CountType.OPENING, 5, {self.flour: "100"}, today=True)
        tz = ZoneInfo(self.business.timezone)
        self.date = business_date_for(self.business)
        self.due = deadline_at_for(self.business, self.date, CountType.CLOSING)
        self.early = datetime.combine(self.date, time(hour=self.due.hour - 2, minute=28), tzinfo=tz)

    def close(self, **extra):
        lines = [
            {"stock_item": self.flour.id, "state": "counted", "counted_qty": "100"},
            {"stock_item": self.milk.id, "state": "skipped"},
            {"stock_item": self.eggs.id, "state": "skipped"},
            {"stock_item": self.salt.id, "state": "skipped"},
        ]
        with mock.patch("django.utils.timezone.now", return_value=self.early):
            return self.api.post(
                f"{self.base}/counts/",
                {"type": "closing", "idempotency_key": "c-1", "lines": lines, **extra},
                format="json",
            )

    def test_closing_before_its_time_asks_first(self):
        response = self.close()
        self.assertEqual(response.status_code, 409, response.content)
        body = response.json()
        self.assertEqual(body["error"]["code"], "closing_early")
        self.assertRegex(
            body["error"]["message"], r"It's only \d+:28 pm\. Are you closing for the day\?"
        )
        self.assertFalse(
            StockCount.objects.filter(
                count_type=CountType.CLOSING, business_date=self.date
            ).exists()
        )

    def test_close_early_saves_it(self):
        self.assertEqual(self.close(close_early=True).status_code, 201)

    def test_after_the_closing_time_nothing_is_asked(self):
        late = self.due + timedelta(minutes=5)
        lines = [
            {"stock_item": i.id, "state": "skipped"} for i in (self.milk, self.eggs, self.salt)
        ] + [{"stock_item": self.flour.id, "state": "counted", "counted_qty": "100"}]
        with mock.patch("django.utils.timezone.now", return_value=late):
            response = self.api.post(
                f"{self.base}/counts/",
                {"type": "closing", "idempotency_key": "c-2", "lines": lines},
                format="json",
            )
        self.assertEqual(response.status_code, 201, response.content)


class DayBoundaryTests(CountChainTestBase):
    """At 00:30 IST the calendar date has moved on but the business day (it starts at 05:00) has not."""

    NOW = JUST_AFTER_MIDNIGHT_IST
    PINNED = True

    def test_the_business_day_is_still_yesterday_at_half_past_midnight(self):
        self.assertEqual(timezone.localdate().isoformat(), "2026-12-16")
        self.assertEqual(business_date_for(self.business).isoformat(), "2026-12-15")

    def test_a_closing_count_after_midnight_belongs_to_the_day_before_and_is_not_early(self):
        self.count(CountType.CLOSING, 30, {self.flour: "100"})
        self.count(CountType.OPENING, 5, {self.flour: "100"}, today=True)
        lines = [
            {"stock_item": self.flour.id, "state": "counted", "counted_qty": "100"},
            {"stock_item": self.milk.id, "state": "skipped"},
            {"stock_item": self.eggs.id, "state": "skipped"},
            {"stock_item": self.salt.id, "state": "skipped"},
        ]
        response = self.api.post(
            f"{self.base}/counts/",
            {"type": "closing", "idempotency_key": "late-1", "lines": lines},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        saved = StockCount.objects.get(count_type=CountType.CLOSING, business_date="2026-12-15")
        self.assertEqual(saved.business_date.isoformat(), "2026-12-15")


class ExpectedStockTests(CountChainTestBase):
    def setUp(self):
        super().setUp()
        self.dish = SellItem.objects.create(
            business=self.business,
            name="Naan",
            selling_price=Decimal("30"),
            recipe_status=RecipeStatus.CONFIRMED,
            created_by=self.owner,
        )
        SellItemIngredient.objects.create(
            sell_item=self.dish, stock_item=self.flour, quantity=Decimal("50")
        )

    def day_of(self, hours_ago):
        """The plain calendar date a moment `hours_ago` hours back falls on: a Sale is recorded under
        that, not under the (05:00-shifted) business day a count belongs to."""
        return timezone.localdate(timezone.now() - timedelta(hours=hours_ago))

    def sale(self, source, qty, business_date, created_hours_ago):
        sale = Sale.objects.create(
            business=self.business,
            sell_item=self.dish,
            business_date=business_date,
            quantity=Decimal(qty),
            amount=Decimal("10"),
            recorded_by=self.owner,
            source=source,
        )
        Sale.objects.filter(id=sale.id).update(
            created_at=timezone.now() - timedelta(hours=created_hours_ago)
        )

    def test_a_bill_made_before_the_count_is_not_subtracted_again_after_it(self):
        self.count(CountType.OPENING, 2, {self.flour: "1000"})  # the 11:00 opening
        self.sale("invoice", "4", self.day_of(hours_ago=3), created_hours_ago=3)  # the 10:30 bill
        self.assertEqual(
            estimated_stock_now(self.business, self.flour)["estimate"], Decimal("1000")
        )
        self.sale("invoice", "2", self.day_of(hours_ago=1), created_hours_ago=1)  # after the count
        self.assertEqual(estimated_stock_now(self.business, self.flour)["estimate"], Decimal("900"))

    def hours_into_the_day(self):
        """How long ago this business day began (it starts at 05:00), so a fixture can put its opening
        and its bills inside the day whatever time the test runs at."""
        tz = ZoneInfo(self.business.timezone)
        start = datetime.combine(
            business_date_for(self.business),
            time(hour=self.business.settings.day_starts_hour),
            tzinfo=tz,
        )
        return max((timezone.now() - start).total_seconds() / 3600, 0.05)

    def test_the_gap_leaves_out_a_bill_made_before_the_previous_count(self):
        span = self.hours_into_the_day()
        opening_ago, early_ago, late_ago = span * 0.6, span * 0.8, span * 0.3
        self.count(CountType.OPENING, opening_ago, {self.flour: "1000"}, today=True)
        closing = self.count(CountType.CLOSING, 0, {self.flour: "900"}, today=True)
        self.sale("invoice", "4", self.day_of(hours_ago=early_ago), created_hours_ago=early_ago)
        self.sale("invoice", "2", self.day_of(hours_ago=late_ago), created_hours_ago=late_ago)
        row = {r["stock_item_name"]: r for r in lines_with_gap(self.business, closing)}["Flour"]
        self.assertEqual(
            row["expected_used"], Decimal("100")
        )  # only the 2 portions after the opening

    def test_a_manual_sale_for_yesterday_entered_today_still_counts_on_yesterday(self):
        self.count(CountType.CLOSING, 40, {self.flour: "1000"})
        yesterday = timezone.localdate() - timedelta(days=1)
        self.sale("manual", "3", yesterday, created_hours_ago=0)  # typed in just now
        self.assertEqual(estimated_stock_now(self.business, self.flour)["estimate"], Decimal("850"))


FIVE_TO_FIVE_IST = datetime(2026, 12, 15, 23, 20, tzinfo=ZoneInfo("UTC"))  # 04:50 on the 16th


class GapBusinessDayMixin:
    """A closing count saved after midnight belongs to the business day before, so only that day needs
    sales: the new calendar date having none yet must not make the gap "sales missing"."""

    def setUp(self):
        super().setUp()
        self.dish = SellItem.objects.create(
            business=self.business,
            name="Naan",
            selling_price=Decimal("30"),
            recipe_status=RecipeStatus.CONFIRMED,
            created_by=self.owner,
        )
        SellItemIngredient.objects.create(
            sell_item=self.dish, stock_item=self.flour, quantity=Decimal("50")
        )

    def ago(self, day, hour, minute=0):
        """Hours back from the frozen now to this IST wall-clock time on a day of December 2026."""
        moment = datetime(2026, 12, day, hour, minute, tzinfo=ZoneInfo("Asia/Kolkata"))
        return (self.NOW - moment).total_seconds() / 3600

    def bill(self, qty, day, hour, minute=0):
        moment_ago = self.ago(day, hour, minute)
        sale = Sale.objects.create(
            business=self.business,
            sell_item=self.dish,
            business_date=timezone.localdate(timezone.now() - timedelta(hours=moment_ago)),
            quantity=Decimal(qty),
            amount=Decimal("30"),
            recorded_by=self.owner,
            source="invoice",
        )
        Sale.objects.filter(id=sale.id).update(
            created_at=timezone.now() - timedelta(hours=moment_ago)
        )

    def flour_row(self, closing):
        return {r["stock_item_name"]: r for r in lines_with_gap(self.business, closing)}["Flour"]

    def counts(self):
        self.count(CountType.OPENING, self.ago(15, 10), {self.flour: "1000"}, today=True)
        return self.count(CountType.CLOSING, 0, {self.flour: "900"}, today=True)

    def test_the_closing_on_business_day_15th_is_comparable_with_sales_on_the_15th(self):
        self.assertEqual(business_date_for(self.business).isoformat(), "2026-12-15")
        closing = self.counts()
        self.bill("2", 15, 20)
        row = self.flour_row(closing)
        self.assertEqual(row["gap_reason"], None, row["gap_reason"])
        self.assertEqual(row["gap_status"], "ok")
        self.assertEqual(row["expected_used"], Decimal("100"))

    def test_a_bill_rung_up_after_midnight_counts_for_the_day_before(self):
        closing = self.counts()
        self.bill("2", 16, 0, 10)  # 00:10 on the 16th: business day the 15th
        row = self.flour_row(closing)
        self.assertEqual(row["gap_status"], "ok", row["gap_reason"])

    def test_a_day_with_no_sales_still_says_sales_missing(self):
        closing = self.counts()
        row = self.flour_row(closing)
        self.assertEqual(row["gap_status"], "not_comparable")
        self.assertEqual(row["gap_reason"]["code"], "sales_missing")
        self.assertEqual(row["gap_reason"]["dates"], ["2026-12-15"])  # the 15th, not the 16th

    def test_the_batched_gap_agrees(self):
        closing = self.counts()
        self.bill("2", 15, 20)
        fast = lines_with_gap(self.business, closing)
        slow = lines_with_gap(self.business, closing, batched=False)
        self.assertEqual(fast, slow)


class GapAtHalfPastMidnightTests(GapBusinessDayMixin, CountChainTestBase):
    NOW = JUST_AFTER_MIDNIGHT_IST
    PINNED = True


class GapAtTenToFiveTests(GapBusinessDayMixin, CountChainTestBase):
    NOW = FIVE_TO_FIVE_IST
    PINNED = True
