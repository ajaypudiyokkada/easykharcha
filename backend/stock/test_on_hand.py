"""Today / Stock tab: stock on hand = last count + purchases since, and the Today wastage value.
Run with: python manage.py test stock.test_on_hand"""

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from counts.models import CountLine, CountLineState, CountType, StockCount
from purchases.models import Purchase, PurchaseLine
from stock.models import StockItem
from wastage.models import WastageEntry


class OnHandTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100005000", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Shop", business_type="cafe")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"
        self.item = StockItem.objects.create(
            business=self.business,
            name="Coke",
            unit="can",
            unit_family="count",
            created_by=self.owner,
        )

    def buy(self, qty, when):
        purchase = Purchase.objects.create(
            business=self.business,
            purchase_date_time=when,
            total_amount=Decimal("0"),
            recorded_by=self.owner,
        )
        PurchaseLine.objects.create(
            purchase=purchase,
            stock_item=self.item,
            quantity=Decimal(qty),
            unit_price=Decimal("30"),
            line_total=Decimal(qty) * 30,
        )

    def count(self, qty):
        count = StockCount.objects.create(
            business=self.business,
            count_type=CountType.OPENING,
            business_date=timezone.localdate(),
            counted_by=self.owner,
            deadline_at=timezone.now(),
        )
        CountLine.objects.create(
            count=count,
            stock_item=self.item,
            counted_qty=Decimal(qty),
            state=CountLineState.COUNTED,
        )
        return count

    def row(self):
        rows = self.api.get(self.base + "stock-items/").json()
        return next(r for r in rows if r["id"] == self.item.id)

    def test_counted_zero_then_bought_48(self):
        self.count("0")
        self.buy("48", timezone.now() + timedelta(minutes=5))
        row = self.row()
        self.assertEqual(Decimal(row["stock_on_hand"]), Decimal("48"))
        self.assertEqual(row["on_hand_basis"], "counted")

    def test_purchase_before_the_count_is_not_added_again(self):
        self.buy("10", timezone.now() - timedelta(days=1))
        self.count("4")
        self.assertEqual(Decimal(self.row()["stock_on_hand"]), Decimal("4"))

    def test_never_counted_uses_purchases_only(self):
        self.buy("48", timezone.now())
        row = self.row()
        self.assertEqual(Decimal(row["stock_on_hand"]), Decimal("48"))
        self.assertEqual(row["on_hand_basis"], "bought_only")

    def test_nothing_known(self):
        row = self.row()
        self.assertIsNone(row["stock_on_hand"])
        self.assertEqual(row["on_hand_basis"], "none")

    def test_deleted_purchase_is_ignored(self):
        self.count("2")
        self.buy("10", timezone.now() + timedelta(minutes=5))
        Purchase.objects.update(is_deleted=True)
        self.assertEqual(Decimal(self.row()["stock_on_hand"]), Decimal("2"))

    def test_today_wastage_value_for_the_owner(self):
        WastageEntry.objects.create(
            business=self.business,
            stock_item=self.item,
            quantity=Decimal("3"),
            reason="spoiled",
            recorded_by=self.owner,
            unit_cost_at_entry=Decimal("30"),
        )
        data = self.api.get(self.base + "today/").json()
        self.assertEqual(Decimal(data["wastage_value_today"]), Decimal("90"))
        self.assertEqual(data["wastage_entries_today"], 1)
