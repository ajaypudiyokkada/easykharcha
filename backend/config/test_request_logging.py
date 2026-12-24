"""StockVersionMiddleware and SlowRequestMiddleware. Run with: python manage.py test config.test_request_logging"""

import json

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from stock.on_hand_batch import stock_version
from stock.perf_seed import seed


class Holder:
    pass


class MiddlewareTests(TestCase):
    def setUp(self):
        cache.clear()
        self.h = Holder()
        seed(self.h, items=4, days=3, dishes=3, mobile="9100008301")
        self.api = APIClient()
        self.api.force_authenticate(self.h.owner)
        self.base = f"/api/v1/businesses/{self.h.business.id}/"

    def test_a_successful_api_write_bumps_the_stock_version(self):
        before = stock_version(self.h.business.id)
        item = self.h.stock[0]
        res = self.api.patch(
            f"{self.base}stock-items/{item.id}/", {"usual_price": "9"}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertNotEqual(stock_version(self.h.business.id), before)

    def test_a_failed_write_or_a_read_does_not(self):
        item = self.h.stock[0]
        before = stock_version(self.h.business.id)
        self.api.get(f"{self.base}stock-items/")
        bad = self.api.patch(
            f"{self.base}stock-items/{item.id}/", {"usual_price": "-5"}, format="json"
        )
        self.assertGreaterEqual(bad.status_code, 400)
        self.assertEqual(stock_version(self.h.business.id), before)

    @override_settings(SLOW_REQUEST_MS=0)
    def test_a_slow_api_request_is_logged_as_one_json_line(self):
        with self.assertLogs("easykharcha.slow", level="WARNING") as logs:
            self.api.get(f"{self.base}stock-items/")
        entry = json.loads(logs.records[0].getMessage())
        self.assertEqual(entry["event"], "slow_request")
        self.assertEqual(entry["path"], f"{self.base}stock-items/")
        self.assertEqual((entry["method"], entry["status"]), ("GET", 200))
        self.assertGreater(entry["queries"], 0)
        self.assertIn("ms", entry)

    def test_a_fast_request_is_not_logged(self):
        with self.assertNoLogs("easykharcha.slow", level="WARNING"):
            self.api.get(f"{self.base}stock-items/")
