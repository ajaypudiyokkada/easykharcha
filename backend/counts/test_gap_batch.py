"""The batched gap numbers (counts/gap.py GapBatch) equal the one-line-at-a-time reference.
Run with: python manage.py test counts.test_gap_batch"""

from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from counts.gap import lines_with_gap, unit_cost_for, unit_costs_for
from counts.models import CountLine, CountLineState, CountType, StockCount
from purchases.models import PurchaseLine
from stock.models import StockItem
from stock.perf_seed import seed


class GapBatchTests(TestCase):
    def setUp(self):
        cache.clear()
        seed(self, items=20, days=12, dishes=10, mobile="9100008100")
        self.closing = StockCount.objects.create(
            business=self.business,
            count_type=CountType.CLOSING,
            business_date=timezone.localdate(),
            counted_by=self.owner,
            deadline_at=timezone.now(),
        )
        StockCount.objects.filter(id=self.closing.id).update(submitted_at=timezone.now())
        self.closing.refresh_from_db()
        for n, item in enumerate(self.stock):
            if n % 7 == 6:
                CountLine.objects.create(
                    count=self.closing, stock_item=item, state=CountLineState.SKIPPED
                )
            else:
                CountLine.objects.create(
                    count=self.closing,
                    stock_item=item,
                    counted_qty=Decimal(3 + n * 2),
                    state=CountLineState.COUNTED,
                    prefilled=n % 5 == 0,
                )

    def test_every_field_of_every_line_matches_the_reference(self):
        fast = lines_with_gap(self.business, self.closing)
        slow = lines_with_gap(self.business, self.closing, batched=False)
        self.assertEqual(len(fast), len(self.stock))
        self.assertEqual(fast, slow)
        # The comparison is only meaningful if the data reaches the real branches.
        self.assertIn("ok", {row["gap_status"] for row in fast})
        reasons = {(row["gap_reason"] or {}).get("code") for row in fast}
        self.assertTrue({"sales_missing", "not_sold", "no_previous_count"} <= reasons)
        self.assertTrue(any(row["flagged"] for row in fast))

    def test_the_batch_uses_a_fixed_number_of_queries(self):
        with CaptureQueriesContext(connection) as ctx:
            lines_with_gap(self.business, self.closing)
        self.assertLessEqual(len(ctx), 20)

    def test_batched_unit_costs_match_the_per_item_rule(self):
        # One item with no purchase falls back to its usual price, another has neither.
        StockItem.objects.filter(id=self.stock[0].id).update(usual_price=Decimal("7"))
        PurchaseLine.objects.filter(stock_item=self.stock[0]).delete()
        items = list(StockItem.objects.filter(business=self.business))
        costs = unit_costs_for(items)
        for item in items:
            self.assertEqual(costs[item.id], unit_cost_for(item), item.name)
        self.assertEqual(costs[self.stock[0].id], Decimal("7"))

    def test_a_count_with_no_earlier_count_has_no_comparison(self):
        first = StockCount.objects.create(
            business=self.business,
            count_type=CountType.OPENING,
            business_date=timezone.localdate() - timedelta(days=400),
            counted_by=self.owner,
            deadline_at=timezone.now(),
        )
        StockCount.objects.filter(id=first.id).update(
            submitted_at=timezone.now() - timedelta(days=400)
        )
        first.refresh_from_db()
        CountLine.objects.create(
            count=first,
            stock_item=self.stock[0],
            counted_qty=Decimal("1"),
            state=CountLineState.COUNTED,
        )
        # Items not in any earlier count: nothing to compare.
        rows = {r["stock_item"]: r for r in lines_with_gap(self.business, first)}
        self.assertEqual(rows[self.stock[0].id]["gap_status"], "not_comparable")
