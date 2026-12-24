"""The batched stock figures give exactly what the old per-item functions give, in a fixed number of
queries. Run with: python manage.py test stock.test_on_hand_batch"""

import tempfile
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.core.cache.backends.filebased import FileBasedCache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from purchases.models import Purchase, PurchaseLine
from stock import on_hand_batch
from stock.low_stock import (
    avg_daily_expected_usage,
    estimated_stock_bought_only,
    estimated_stock_now,
)
from stock.models import (
    StockItem,
)
from stock.perf_seed import seed


class BatchMatchesPerItemTests(TestCase):
    def setUp(self):
        cache.clear()
        seed(self)

    def old(self, item, as_of):
        today = timezone.localdate()
        return (
            estimated_stock_now(self.business, item, as_of=as_of),
            estimated_stock_bought_only(self.business, item, as_of=as_of),
            avg_daily_expected_usage(self.business, item, today),
        )

    def test_the_numbers_are_identical_for_every_item(self):
        as_of = timezone.now()
        new = on_hand_batch.compute(self.business, self.stock, as_of)
        kinds = {"counted": 0, "bought_only": 0, "none": 0}
        for item in self.stock:
            estimate, bought_only, avg = self.old(item, as_of)
            got = new[item.id]
            self.assertEqual(got.estimate, estimate, item.name)
            self.assertEqual(got.avg_daily, avg, item.name)
            if estimate is None:
                self.assertEqual(got.bought_only, bought_only, item.name)
                kinds["bought_only" if bought_only is not None else "none"] += 1
            else:
                kinds["counted"] += 1
        self.assertGreater(kinds["counted"], 3)
        self.assertGreaterEqual(kinds["bought_only"] + kinds["none"], 1)
        self.assertTrue(any(f.avg_daily > 0 for f in new.values()))

    def test_the_numbers_are_identical_with_purchases_timed_ahead(self):
        as_of = timezone.now() + timedelta(days=1)
        new = on_hand_batch.compute(self.business, self.stock, as_of)
        for item in self.stock:
            estimate, bought_only, _ = self.old(item, as_of)
            self.assertEqual(new[item.id].estimate, estimate, item.name)
            if estimate is None:
                self.assertEqual(new[item.id].bought_only, bought_only, item.name)

    def test_the_batch_needs_a_fixed_number_of_queries(self):
        as_of = timezone.now()
        with CaptureQueriesContext(connection) as small:
            on_hand_batch.compute(self.business, self.stock[:3], as_of)
        with CaptureQueriesContext(connection) as full:
            on_hand_batch.compute(self.business, self.stock, as_of)
        # Never more than nine, whether it covers three items or all of them.
        self.assertLessEqual(len(small), 9)
        self.assertLessEqual(len(full), 9)


class BatchCacheTests(TestCase):
    def setUp(self):
        cache.clear()
        seed(self, items=6, days=10)

    def test_a_second_read_is_served_from_the_cache(self):
        on_hand_batch.figures(self.business)
        with CaptureQueriesContext(connection) as ctx:
            on_hand_batch.figures(self.business)
        self.assertEqual(len(ctx), 0)

    def test_bumping_the_version_recomputes(self):
        first = on_hand_batch.figures(self.business)
        item = self.stock[0]
        PurchaseLine.objects.create(
            purchase=Purchase.objects.create(
                business=self.business,
                purchase_date_time=timezone.now(),
                total_amount=Decimal("0"),
                recorded_by=self.owner,
            ),
            stock_item=item,
            quantity=Decimal("100"),
            unit_price=Decimal("1"),
            line_total=Decimal("100"),
        )
        on_hand_batch.bump_stock_version(self.business.id)
        second = on_hand_batch.figures(self.business)
        self.assertEqual(
            second[item.id].estimate["estimate"] - first[item.id].estimate["estimate"],
            Decimal("100"),
        )

    def test_an_item_the_cache_does_not_cover_is_worked_out_on_the_spot(self):
        gone = self.stock[1]
        StockItem.objects.filter(id=gone.id).update(active=False)
        cache.clear()
        figs = on_hand_batch.figures(self.business, [gone])
        self.assertIn(gone.id, figs)


class SharedFileCacheTests(TestCase):
    """Backend and worker run in separate containers. In production both mount the same cache
    directory (the ek_cache volume), so a stock change made by the worker, such as an AI menu setup
    or a count import, bumps a version the web side sees at once. Two cache handles on one
    directory stand in for the two processes."""

    def setUp(self):
        seed(self, items=6, days=5)
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.web = FileBasedCache(self._dir.name, {})
        self.worker = FileBasedCache(self._dir.name, {})

    def test_a_stock_change_made_by_the_worker_shows_on_the_web_side_at_once(self):
        with mock.patch.object(on_hand_batch, "cache", self.web):
            before = on_hand_batch.figures(self.business)
            self.assertEqual(len(before), 6)
        # The worker finishes an EK setup: new stock items are saved, and the signal bumps the
        # version in the shared directory.
        with mock.patch.object(on_hand_batch, "cache", self.worker):
            StockItem.objects.create(
                business=self.business,
                name="Hazelnut syrup",
                unit="piece",
                unit_family="count",
                created_by=self.owner,
            )
        with mock.patch.object(on_hand_batch, "cache", self.web):
            after = on_hand_batch.figures(self.business)
        self.assertEqual(len(after), 7)

    def test_separate_cache_directories_would_not_see_each_other(self):
        """The reason the volume exists: with a private cache the web side keeps its old numbers."""
        private = FileBasedCache(tempfile.mkdtemp(dir=self._dir.name), {})
        with mock.patch.object(on_hand_batch, "cache", self.web):
            on_hand_batch.figures(self.business)
        with mock.patch.object(on_hand_batch, "cache", private):
            on_hand_batch.bump_stock_version(self.business.id)
        with mock.patch.object(on_hand_batch, "cache", self.web):
            self.assertEqual(
                on_hand_batch.stock_version(self.business.id),
                "0",
            )
