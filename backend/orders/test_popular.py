"""Popular items on New order. Run with: python manage.py test orders.test_popular"""

from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from sales.models import Sale
from stock.models import SellItem


class PopularItemsTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100001000", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Pop Cafe", business_type="cafe")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.url = f"/api/v1/businesses/{self.business.id}/orders/popular/"

    def item(self, name):
        return SellItem.objects.create(
            business=self.business, name=name, selling_price=Decimal("10"), created_by=self.owner
        )

    def sell(self, item, quantity, days_ago=0):
        Sale.objects.create(
            business=self.business,
            sell_item=item,
            business_date=timezone.localdate() - timezone.timedelta(days=days_ago),
            quantity=Decimal(quantity),
            amount=Decimal("10"),
            recorded_by=self.owner,
        )

    def test_top_sellers_by_quantity_last_30_days(self):
        tea, cake, old = self.item("Tea"), self.item("Cake"), self.item("Old")
        self.sell(tea, "5")
        self.sell(cake, "9")
        self.sell(old, "100", days_ago=45)  # too old
        res = self.api.get(self.url)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["item_ids"], [cake.id, tea.id])

    def test_only_this_business_and_needs_permission(self):
        other_owner = User.objects.create_user(mobile="9100001001", name="P", password="x-Pass-1")
        other = create_business(user=other_owner, name="Other", business_type="cafe")
        theirs = SellItem.objects.create(
            business=other, name="Theirs", selling_price=Decimal("10"), created_by=other_owner
        )
        Sale.objects.create(
            business=other,
            sell_item=theirs,
            business_date=timezone.localdate(),
            quantity=Decimal("3"),
            amount=Decimal("1"),
            recorded_by=other_owner,
        )
        self.assertEqual(self.api.get(self.url).json()["item_ids"], [])
        stranger = APIClient()
        stranger.force_authenticate(other_owner)
        self.assertEqual(stranger.get(self.url).status_code, 403)
