"""The closing-count gap compares each item with its OWN last count, whichever count that was."""

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from businesses.creation import create_business
from counts.gap import lines_with_gap
from counts.models import CountLine, CountLineState, CountType, StockCount
from purchases.models import Purchase, PurchaseLine
from stock.models import StockItem, Unit
from wastage.models import WastageEntry, WastageReason


class GapPerItemTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100011100", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Wings", business_type="restaurant")
        self.flour = self.item("Flour")
        self.milk = self.item("Milk")

    def item(self, name):
        return StockItem.objects.create(
            business=self.business,
            name=name,
            unit=Unit.G,
            unit_family="weight",
            created_by=self.owner,
        )

    def count(self, kind, hours_ago, quantities):
        count = StockCount.objects.create(
            business=self.business,
            count_type=kind,
            business_date=timezone.localdate() - timedelta(days=int(hours_ago)),
            counted_by=self.owner,
            deadline_at=timezone.now(),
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
        return count

    def test_each_item_uses_its_own_last_count_and_what_happened_since(self):
        self.count(CountType.OPENING, 30, {self.flour: "1000", self.milk: "500"})
        # The middle count only has milk: flour's last count is still the earlier one.
        self.count(CountType.CLOSING, 20, {self.milk: "400"})
        purchase = Purchase.objects.create(
            business=self.business,
            purchase_date_time=timezone.now() - timedelta(hours=10),
            total_amount=Decimal("10"),
            recorded_by=self.owner,
        )
        for item, qty in ((self.flour, "300"), (self.milk, "100")):
            PurchaseLine.objects.create(
                purchase=purchase,
                stock_item=item,
                quantity=Decimal(qty),
                unit_price=Decimal("1"),
                line_total=Decimal("1"),
            )
        waste = WastageEntry.objects.create(
            business=self.business,
            stock_item=self.flour,
            quantity=Decimal("50"),
            reason=WastageReason.values[0],
            recorded_by=self.owner,
        )
        WastageEntry.objects.filter(id=waste.id).update(
            recorded_at=timezone.now() - timedelta(hours=5)
        )
        closing = self.count(CountType.CLOSING, 1, {self.flour: "900", self.milk: "350"})

        rows = {row["stock_item_name"]: row for row in lines_with_gap(self.business, closing)}
        flour, milk = rows["Flour"], rows["Milk"]
        # Flour: 1000 (its own last count, 30 h ago) + 300 bought - 50 wasted - 900 counted now = 350 used.
        self.assertEqual(flour["previous_counted_qty"], Decimal("1000"))
        self.assertEqual(flour["quantity_bought_since"], Decimal("300"))
        self.assertEqual(flour["quantity_wasted_since"], Decimal("50"))
        self.assertEqual(flour["used_since_last_count"], Decimal("350"))
        # Milk: 400 (the closing 20 h ago, not the older 500) + 100 bought - 0 - 350 = 150 used.
        self.assertEqual(milk["previous_counted_qty"], Decimal("400"))
        self.assertEqual(milk["used_since_last_count"], Decimal("150"))
