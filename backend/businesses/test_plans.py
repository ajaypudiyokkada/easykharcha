"""Plan limits: Growth and Pro (there is no Free plan). One test per limit. Run with:
python manage.py test businesses.test_plans"""

from datetime import UTC, datetime
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from businesses.models import Business, BusinessSettings, BusinessUsage
from businesses.plans import (
    PLANS,
    PlanKey,
    PlanLimitReached,
    consume_ai_photos,
    consume_whatsapp_bill,
    plan_def,
    plan_summary,
)
from invoices.models import Invoice
from stock.models import SellItem
from whatsapp import client as wa_client
from whatsapp.service import send_queued


def team_body(n):
    return {"mobile": f"91000{n:05d}", "role": "helper", "name": "H", "secret": "4827"}


class LimitTests(TestCase):
    plan = "growth"

    def setUp(self):
        cache.clear()
        self.owner = User.objects.create_user(
            mobile="9100000301", name="Owner", password="x-Pass-1"
        )
        self.business = create_business(user=self.owner, name="Limit Cafe")
        Business.objects.filter(pk=self.business.pk).update(plan=self.plan)
        self.business.refresh_from_db()
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"

    def add_team(self, count):
        for i in range(count):
            res = self.client.post(self.base + "team/", team_body(i + 1), format="json")
            self.assertEqual(res.status_code, 201, res.content)

    def next_month(self):
        """Patches the clock to the 1st of next month, for 'works again on the 1st'."""
        return mock.patch(
            "django.utils.timezone.now",
            return_value=datetime(2099, 1, 1, 9, 0, tzinfo=UTC),
        )

    def used(self, field):
        row = BusinessUsage.objects.filter(business=self.business).first()
        return getattr(row, field) if row else 0

    def bill_with_phone(self, n):
        item = SellItem.objects.filter(business=self.business).first() or SellItem.objects.create(
            business=self.business,
            name="Wings",
            selling_price=Decimal("450"),
            created_by=self.owner,
        )
        res = self.client.post(
            self.base + "invoices/",
            {
                "sale_date": "2026-12-20",
                "lines": [{"sell_item": item.id, "quantity": "1", "rate": "450"}],
                "idempotency_key": f"lim{n}",
                "customer_name": "Meera",
                "customer_phone": "9876543210",
                "payment": {"lines": [{"mode": "cash", "amount": "450"}]},
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        return Invoice.objects.get(pk=res.json()["id"])

    def send_one(self, invoice):
        with mock.patch.object(
            wa_client, "post_json", return_value={"messages": [{"id": "wamid.X"}]}
        ):
            send_queued()
        invoice.refresh_from_db()
        return invoice


class GrowthLimitTests(LimitTests):
    plan = "growth"

    def test_the_eleventh_team_member_is_refused(self):
        self.add_team(10)
        res = self.client.post(self.base + "team/", team_body(11), format="json")
        self.assertEqual(res.status_code, 403)
        self.assertIn("team members", res.json()["error"]["message"])

    def test_the_61st_ai_photo_is_refused_and_works_again_on_the_1st(self):
        consume_ai_photos(self.business, 60)
        with self.assertRaises(PlanLimitReached) as caught:
            consume_ai_photos(self.business, 1)
        message = str(caught.exception.detail)
        self.assertIn("60 photo readings", message)
        self.assertIn("Talk to sales", message)
        self.assertIn("wait until 1 ", message)
        with self.next_month():
            consume_ai_photos(self.business, 1)  # a new month: no error

    def test_the_501st_whatsapp_bill_is_not_sent_but_the_bill_is_saved(self):
        BusinessSettings.objects.filter(business=self.business).update(whatsapp_auto_bills=True)
        with (
            mock.patch("django.conf.settings.WA_TOKEN", "t"),
            mock.patch("django.conf.settings.WA_PHONE_NUMBER_ID", "1"),
        ):
            for _ in range(500):
                self.assertTrue(consume_whatsapp_bill(self.business))
            invoice = self.send_one(self.bill_with_phone(1))
            self.assertEqual(invoice.wa_status, "failed")
            self.assertIn("limit", invoice.wa_error)
            self.assertEqual(self.used("whatsapp_bills_sent"), 500)
            # the counter starts again on the 1st: the next bill goes out
            with self.next_month():
                again = self.send_one(self.bill_with_phone(2))
                self.assertEqual(again.wa_status, "sent")
                self.assertEqual(
                    BusinessUsage.objects.filter(
                        business=self.business, whatsapp_bills_sent=1
                    ).count(),
                    1,
                )

    def test_reports_return_the_full_history(self):
        res = self.client.get(self.base + "reports/summary/?period=90d")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["period"], "90d")

    def test_alerts_are_open(self):
        res = self.client.get(self.base + "alerts/")
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("locked", res.json())

    def test_kitchen_tokens_and_floor_work(self):
        res = self.client.patch(
            self.base + "settings/", {"kitchen_tokens_enabled": True}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self.client.get(self.base + "floor/").status_code, 200)
        self.assertEqual(self.client.get(self.base + "kitchen/tokens/").status_code, 200)

    def test_recipes_have_no_dish_limit(self):
        self.assertIsNone(plan_def(self.business).recipe_dishes)


class ProLimitTests(LimitTests):
    plan = "pro"

    def test_the_eleventh_team_member_works(self):
        self.add_team(11)

    def test_ai_is_refused_after_200(self):
        consume_ai_photos(self.business, 200)
        with self.assertRaises(PlanLimitReached):
            consume_ai_photos(self.business, 1)

    def test_whatsapp_is_refused_after_2500(self):
        BusinessUsage.objects.create(
            business=self.business,
            month=__import__("businesses.plans", fromlist=["month_start"]).month_start(
                self.business
            ),
            whatsapp_bills_sent=2500,
        )
        self.assertFalse(consume_whatsapp_bill(self.business))


class OnlyTwoPlansTests(LimitTests):
    def test_no_free_plan_is_defined_or_offered(self):
        self.assertEqual(set(PLANS), {"growth", "pro"})
        self.assertEqual([key for key, _ in PlanKey.CHOICES], ["growth", "pro"])
        field = Business._meta.get_field("plan")
        self.assertEqual([key for key, _ in field.choices], ["growth", "pro"])

    def test_the_api_never_offers_free(self):
        body = self.client.get("/api/v1/me/").content.decode()
        self.assertNotIn("Free", body)
        self.assertNotIn('"free"', body)
        self.assertEqual(plan_summary(self.business)["plan"], "growth")

    def test_a_leftover_free_row_gets_growth_limits(self):
        Business.objects.filter(pk=self.business.pk).update(plan="free")
        self.business.refresh_from_db()
        self.assertEqual(plan_def(self.business).key, "growth")

    def test_the_plan_api_gives_the_sales_whatsapp_number(self):
        # +91 95358 76464 is the Cloud API bill sender and can't take chats.
        plan = self.client.get("/api/v1/me/").json()["businesses"][0]["plan"]
        self.assertEqual(plan["contact_whatsapp"], "918867464747")
        self.assertEqual(plan["contact_email"], "sales@easykharcha.com")
