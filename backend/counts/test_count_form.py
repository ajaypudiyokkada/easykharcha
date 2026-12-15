"""Setup UX step 3: the compact count form. Run with: python manage.py test counts.test_count_form"""

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from businesses.models import Access, AccessRole
from stock.models import StockItem


class CountFormTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100005000", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Shop", business_type="cafe")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"
        self.rice = StockItem.objects.create(
            business=self.business,
            name="Rice",
            unit="g",
            unit_family="weight",
            group="Groceries",
            created_by=self.owner,
        )
        self.coke = StockItem.objects.create(
            business=self.business,
            name="Coke",
            unit="can",
            unit_family="count",
            pack_size_base_qty=Decimal("24"),
            pack_name="crate",
            group="Beverages",
            created_by=self.owner,
        )

    def form(self, client=None):
        return (client or self.api).get(self.base + "counts/form/?type=opening")

    def item(self, res, name):
        return next(i for i in res.json()["items"] if i["name"] == name)

    def count(self, qty):
        return self.api.post(
            self.base + "counts/",
            {
                "type": "opening",
                "confirm_ids": [self.rice.id],
                "lines": [
                    {"stock_item": self.rice.id, "state": "counted", "counted_qty": qty},
                    {"stock_item": self.coke.id, "state": "skipped"},
                ],
            },
            format="json",
        )

    def test_form_has_group_and_pack_name_and_no_last_count_at_first(self):
        res = self.form()
        self.assertEqual(res.status_code, 200)
        coke = self.item(res, "Coke")
        self.assertEqual((coke["group"], coke["pack_name"]), ("Beverages", "crate"))
        self.assertIsNone(coke["last_qty"])

    def test_owner_sees_the_last_count_but_a_counter_stays_blind(self):
        saved = self.count("6000")
        self.assertEqual(saved.status_code, 201, saved.content)
        self.assertEqual(self.item(self.form(), "Rice")["last_qty"], "6000")
        self.assertIsNone(self.item(self.form(), "Coke")["last_qty"])  # skipped: no value

        chef = User.objects.create_user(mobile="9100005001", name="C", password="x-Pass-1")
        Access.objects.create(user=chef, business=self.business, role=AccessRole.HEAD_CHEF)
        client = APIClient()
        client.force_authenticate(chef)
        self.assertIsNone(self.item(self.form(client), "Rice")["last_qty"])
