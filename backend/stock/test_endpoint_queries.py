"""The Home endpoints answer in a fixed number of queries, however many items, dishes or days of sales
a business has. Run with: python manage.py test stock.test_endpoint_queries"""

from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from stock.perf_seed import seed

# endpoint -> the most queries it may take on the big business (80 items, 40 dishes, 30 days).
LIMITS = {
    "stock-items/": 30,
    "stock/low-stock/": 25,
    "alerts/": 55,
    "today/": 65,
    "reports/summary/?period=7d": 40,
    "sales/day/": 15,
    "sell-items/": 12,
}


class Holder:
    pass


def queries_for(user, business, path: str) -> int:
    cache.clear()
    client = APIClient()
    client.force_authenticate(user)
    with CaptureQueriesContext(connection) as ctx:
        response = client.get(f"/api/v1/businesses/{business.id}/{path}")
    assert response.status_code == 200, (path, response.status_code, response.content[:200])
    return len(ctx)


class EndpointQueryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.small = Holder()
        seed(cls.small, items=8, days=4, dishes=4, mobile="9100008201")
        cls.big = Holder()
        seed(cls.big, items=80, days=30, dishes=40, mobile="9100008202")

    def test_each_endpoint_stays_under_its_limit_on_a_big_business(self):
        for path, limit in LIMITS.items():
            used = queries_for(self.big.owner, self.big.business, path)
            self.assertLessEqual(used, limit, f"{path} took {used} queries")

    def test_query_counts_do_not_grow_with_items_or_days(self):
        for path in LIMITS:
            small = queries_for(self.small.owner, self.small.business, path)
            big = queries_for(self.big.owner, self.big.business, path)
            # A few more queries are fine (an extra alert row, a base); ten times the data is not.
            self.assertLessEqual(big, small + 8, f"{path}: {small} queries small, {big} big")

    def test_a_second_read_of_low_stock_comes_from_the_cache(self):
        client = APIClient()
        client.force_authenticate(self.big.owner)
        url = f"/api/v1/businesses/{self.big.business.id}/stock/low-stock/"
        cache.clear()
        client.get(url)
        with CaptureQueriesContext(connection) as again:
            client.get(url)
        self.assertLessEqual(len(again), 6)

    def test_a_write_makes_the_next_read_fresh(self):
        from decimal import Decimal

        from purchases.models import Purchase, PurchaseLine

        client = APIClient()
        client.force_authenticate(self.big.owner)
        url = f"/api/v1/businesses/{self.big.business.id}/stock-items/"
        cache.clear()
        item = self.big.stock[0]

        def on_hand():
            rows = client.get(url).json()
            return Decimal(next(r for r in rows if r["id"] == item.id)["stock_on_hand"])

        before = on_hand()
        purchase = Purchase.objects.create(
            business=self.big.business,
            purchase_date_time=timezone.now(),
            total_amount=Decimal("0"),
            recorded_by=self.big.owner,
        )
        PurchaseLine.objects.create(
            purchase=purchase,
            stock_item=item,
            quantity=Decimal("250"),
            unit_price=Decimal("1"),
            line_total=Decimal("250"),
        )
        self.assertEqual(on_hand() - before, Decimal("250"))
