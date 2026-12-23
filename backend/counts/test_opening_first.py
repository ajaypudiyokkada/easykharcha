"""The opening count decides what stock exists: it always comes first, even past the closing time."""

from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from businesses.models import Access, AccessRole
from counts.business_day import business_date_for
from counts.models import CountLine, CountLineState, CountType, StockCount
from counts.today_status import status_for
from purchases.models import Purchase, PurchaseLine
from sales.models import Sale
from stock.models import (
    RecipeStatus,
    SellItem,
    SellItemIngredient,
    StockItem,
    Unit,
)
from wastage.models import WastageEntry, WastageReason


class OpeningFirstTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            mobile="9100010100", name="Owner", password="x-Pass-1"
        )
        self.business = create_business(user=self.owner, name="Wings", business_type="restaurant")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}"
        self.flour = StockItem.objects.create(
            business=self.business,
            name="Flour",
            unit=Unit.G,
            unit_family="weight",
            created_by=self.owner,
        )
        # Something was counted before, so this is not the business's very first count.
        old = StockCount.objects.create(
            business=self.business,
            count_type=CountType.CLOSING,
            business_date=timezone.localdate() - timedelta(days=3),
            counted_by=self.owner,
            deadline_at=timezone.now(),
        )
        self.old_closing = old
        CountLine.objects.create(
            count=old,
            stock_item=self.flour,
            counted_qty=Decimal("1000"),
            state=CountLineState.COUNTED,
        )

    def at(self, hour):
        tz = ZoneInfo(self.business.timezone)
        date = business_date_for(self.business)
        return datetime.combine(date, time(hour=hour), tzinfo=tz)

    # --- opening first -------------------------------------------------------------------------

    def test_a_missing_opening_stays_the_next_action_even_after_the_closing_time(self):
        for hour in (9, 14, 23):  # before its deadline, after it, after the closing hour
            status = status_for(self.business, self.at(hour))
            self.assertEqual(status["next_action"], "opening", hour)
            self.assertEqual(status["closing"]["state"], "locked", hour)
        self.assertEqual(status_for(self.business, self.at(14))["opening"]["state"], "late")

    def test_the_closing_count_comes_once_the_opening_is_done(self):
        StockCount.objects.create(
            business=self.business,
            count_type=CountType.OPENING,
            business_date=business_date_for(self.business),
            counted_by=self.owner,
            deadline_at=timezone.now(),
        )
        status = status_for(self.business, self.at(23))
        self.assertEqual(status["next_action"], "closing")
        self.assertEqual(status["opening"]["state"], "done")

    def test_the_api_reports_opening_as_the_next_action(self):
        body = self.api.get(f"{self.base}/counts/today/").json()
        self.assertEqual(body["next_action"], "opening")

    # --- skipping ------------------------------------------------------------------------------

    def test_a_closing_count_is_refused_while_the_opening_is_missing(self):
        response = self.save_closing()
        self.assertEqual(response.status_code, 409, response.content)

    def test_the_owner_can_skip_the_opening_and_then_close(self):
        skip = self.api.post(f"{self.base}/counts/skip-opening/")
        self.assertEqual(skip.status_code, 201, skip.content)
        body = self.api.get(f"{self.base}/counts/today/").json()
        self.assertEqual(body["next_action"], "closing")
        self.assertEqual(body["opening"]["state"], "skipped")
        self.assertTrue(body["closing"]["missing_opening"])
        saved = self.save_closing()
        self.assertEqual(saved.status_code, 201, saved.content)
        self.assertTrue(saved.json()["missing_opening"])

    def test_skipping_twice_is_harmless_and_a_manager_cannot_skip(self):
        self.assertEqual(self.api.post(f"{self.base}/counts/skip-opening/").status_code, 201)
        self.assertEqual(self.api.post(f"{self.base}/counts/skip-opening/").status_code, 200)
        manager = User.objects.create_user(mobile="9100010101", name="M", password="x-Pass-1")
        Access.objects.create(user=manager, business=self.business, role=AccessRole.MANAGER)
        other = APIClient()
        other.force_authenticate(manager)
        self.assertEqual(other.post(f"{self.base}/counts/skip-opening/").status_code, 403)

    def test_an_opening_that_is_already_done_cannot_be_skipped(self):
        StockCount.objects.create(
            business=self.business,
            count_type=CountType.OPENING,
            business_date=business_date_for(self.business),
            counted_by=self.owner,
            deadline_at=timezone.now(),
        )
        self.assertEqual(self.api.post(f"{self.base}/counts/skip-opening/").status_code, 400)

    def save_closing(self):
        return self.api.post(
            f"{self.base}/counts/",
            {
                "type": "closing",
                "idempotency_key": "close-1",
                "close_early": True,
                "lines": [{"stock_item": self.flour.id, "state": "counted", "counted_qty": "800"}],
            },
            format="json",
        )

    # --- stock on hand -------------------------------------------------------------------------

    def stock(self):
        rows = self.api.get(f"{self.base}/stock-items/").json()
        return {row["name"]: row for row in rows}

    def test_on_hand_is_last_count_plus_purchases_minus_wastage_and_usage(self):
        since = timezone.now() - timedelta(hours=2)
        StockCount.objects.filter(id=self.old_closing.id).update(submitted_at=since)
        purchase = Purchase.objects.create(
            business=self.business,
            purchase_date_time=timezone.now() - timedelta(hours=1),
            total_amount=Decimal("10"),
            recorded_by=self.owner,
        )
        PurchaseLine.objects.create(
            purchase=purchase,
            stock_item=self.flour,
            quantity=Decimal("500"),
            unit_price=Decimal("1"),
            line_total=Decimal("10"),
        )
        WastageEntry.objects.create(
            business=self.business,
            stock_item=self.flour,
            quantity=Decimal("100"),
            reason=WastageReason.values[0],
            recorded_by=self.owner,
        )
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
        Sale.objects.create(
            business=self.business,
            sell_item=dish,
            business_date=business_date_for(self.business),
            quantity=Decimal("4"),
            amount=Decimal("120"),
            recorded_by=self.owner,
        )
        row = self.stock()["Flour"]
        # 1000 counted + 500 bought - 100 wasted - (4 sold x 50) used
        self.assertEqual(Decimal(row["stock_on_hand"]), Decimal("1200"))
        self.assertEqual(row["on_hand_basis"], "counted")

    def test_an_item_bought_but_never_counted_is_bought_only(self):
        sugar = StockItem.objects.create(
            business=self.business,
            name="Sugar",
            unit=Unit.G,
            unit_family="weight",
            created_by=self.owner,
        )
        purchase = Purchase.objects.create(
            business=self.business,
            purchase_date_time=timezone.now(),
            total_amount=Decimal("10"),
            recorded_by=self.owner,
        )
        PurchaseLine.objects.create(
            purchase=purchase,
            stock_item=sugar,
            quantity=Decimal("750"),
            unit_price=Decimal("1"),
            line_total=Decimal("10"),
        )
        row = self.stock()["Sugar"]
        self.assertEqual(row["on_hand_basis"], "bought_only")
        self.assertEqual(Decimal(row["stock_on_hand"]), Decimal("750"))

    def test_a_bought_only_item_goes_down_with_sales_and_wastage(self):
        chicken = StockItem.objects.create(
            business=self.business,
            name="Chicken",
            unit=Unit.G,
            unit_family="weight",
            created_by=self.owner,
        )
        bought_at = timezone.now() - timedelta(hours=3)
        purchase = Purchase.objects.create(
            business=self.business,
            purchase_date_time=bought_at,
            total_amount=Decimal("10"),
            recorded_by=self.owner,
        )
        PurchaseLine.objects.create(
            purchase=purchase,
            stock_item=chicken,
            quantity=Decimal("2000"),
            unit_price=Decimal("1"),
            line_total=Decimal("10"),
        )
        row = self.stock()["Chicken"]
        self.assertEqual(row["on_hand_basis"], "bought_only")
        self.assertEqual(Decimal(row["stock_on_hand"]), Decimal("2000"))

        dish = SellItem.objects.create(
            business=self.business,
            name="Tikka",
            selling_price=Decimal("200"),
            recipe_status=RecipeStatus.CONFIRMED,
            created_by=self.owner,
        )
        SellItemIngredient.objects.create(
            sell_item=dish, stock_item=chicken, quantity=Decimal("150")
        )
        Sale.objects.create(
            business=self.business,
            sell_item=dish,
            business_date=business_date_for(self.business),
            quantity=Decimal("4"),
            amount=Decimal("800"),
            recorded_by=self.owner,
        )
        WastageEntry.objects.create(
            business=self.business,
            stock_item=chicken,
            quantity=Decimal("200"),
            reason=WastageReason.values[0],
            recorded_by=self.owner,
        )
        row = self.stock()["Chicken"]
        # 2000 bought - (4 sold x 150) used - 200 wasted
        self.assertEqual(Decimal(row["stock_on_hand"]), Decimal("1200"))
        self.assertEqual(row["on_hand_basis"], "bought_only")

    def test_a_bought_only_item_never_goes_below_zero(self):
        chicken = StockItem.objects.create(
            business=self.business,
            name="Chicken",
            unit=Unit.G,
            unit_family="weight",
            created_by=self.owner,
        )
        purchase = Purchase.objects.create(
            business=self.business,
            purchase_date_time=timezone.now() - timedelta(hours=3),
            total_amount=Decimal("10"),
            recorded_by=self.owner,
        )
        PurchaseLine.objects.create(
            purchase=purchase,
            stock_item=chicken,
            quantity=Decimal("100"),
            unit_price=Decimal("1"),
            line_total=Decimal("10"),
        )
        WastageEntry.objects.create(
            business=self.business,
            stock_item=chicken,
            quantity=Decimal("500"),
            reason=WastageReason.values[0],
            recorded_by=self.owner,
        )
        self.assertEqual(Decimal(self.stock()["Chicken"]["stock_on_hand"]), Decimal("0"))

    def test_an_item_never_counted_or_bought_has_nothing_to_show(self):
        StockItem.objects.create(
            business=self.business,
            name="Salt",
            unit=Unit.G,
            unit_family="weight",
            created_by=self.owner,
        )
        row = self.stock()["Salt"]
        self.assertEqual(row["on_hand_basis"], "none")
        self.assertIsNone(row["stock_on_hand"])
        self.assertIsNone(row["last_purchased_at"])
