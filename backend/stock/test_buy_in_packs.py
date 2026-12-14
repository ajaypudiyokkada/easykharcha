"""Setup UX step 2: buying in packs (crates) and bottles that take real packs.
Run with: python manage.py test stock.test_buy_in_packs"""

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from purchases.models import PurchaseLine
from stock.models import StockItem


class BuyInPacksTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100004000", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Shop", business_type="cafe")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"

    def make_item(self, unit, name="Coke", pack="24", pack_name="crate"):
        return StockItem.objects.create(
            business=self.business,
            name=name,
            unit=unit,
            unit_family="count",
            pack_size_base_qty=Decimal(pack),
            pack_name=pack_name,
            created_by=self.owner,
        )

    def buy(self, item, quantity, price, total, entry_unit):
        return self.api.post(
            self.base + "purchases/",
            {
                "supplier_name": "",
                "purchase_date_time": "2026-12-14T10:00:00Z",
                "note": "",
                "lines": [
                    {
                        "stock_item": item.id,
                        "quantity": quantity,
                        "unit_price": price,
                        "line_total": total,
                        "entry_unit": entry_unit,
                    }
                ],
            },
            format="json",
        )

    def test_two_crates_of_24_adds_48_and_price_per_crate_is_stored_per_can(self):
        item = self.make_item("can")
        res = self.buy(item, "2", "720", "1440.00", "crate")
        self.assertEqual(res.status_code, 201, res.content)
        line = PurchaseLine.objects.get(stock_item=item)
        self.assertEqual(line.quantity, Decimal("48"))
        self.assertEqual(line.unit_price, Decimal("30"))  # 720 per crate / 24 cans
        self.assertEqual(line.line_total, Decimal("1440.00"))

    def test_typing_cans_directly_still_works(self):
        item = self.make_item("can")
        res = self.buy(item, "5", "32", "160.00", "can")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(PurchaseLine.objects.get(stock_item=item).quantity, Decimal("5"))

    def test_bottles_take_packs_like_cans(self):
        item = self.make_item("bottle", name="Water", pack_name="case")
        res = self.buy(item, "3", "240", "720.00", "case")
        self.assertEqual(res.status_code, 201, res.content)
        line = PurchaseLine.objects.get(stock_item=item)
        self.assertEqual(line.quantity, Decimal("72"))
        self.assertEqual(line.unit_price, Decimal("10"))

    def test_pack_name_is_saved_and_defaults_to_pack(self):
        url = self.base + "stock-items/bulk/"
        res = self.api.post(
            url,
            {
                "items": [
                    {"name": "Cola", "unit": "can", "pack_size_base_qty": "12", "pack_name": "box"},
                    {"name": "Chips", "unit": "packet"},
                ]
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        names = {row["name"]: row["pack_name"] for row in res.json()}
        self.assertEqual(names, {"Cola": "box", "Chips": "pack"})
        bad = self.api.post(
            url, {"items": [{"name": "X", "unit": "can", "pack_name": "tub"}]}, format="json"
        )
        self.assertIn(bad.status_code, (400, 422))

    def test_old_bottle_pack_size_is_cleared_by_the_migration_function(self):
        import importlib

        from django.apps import apps

        migration = importlib.import_module(
            "stock.migrations.0016_clear_display_only_bottle_pack_sizes"
        )
        old = self.make_item("bottle", name="Wine", pack="750")
        keep = self.make_item("can", name="Beer", pack="6")
        migration.clear_bottle_pack_sizes(apps, None)
        old.refresh_from_db()
        keep.refresh_from_db()
        self.assertIsNone(old.pack_size_base_qty)
        self.assertEqual(keep.pack_size_base_qty, Decimal("6"))
