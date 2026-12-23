"""Plans and limits (Pricing step 1): the launch trial and its expiry, the AI photo allowance, and the
gates for team size, recipes, alerts and the Kitchen add-on.
Run with: python manage.py test businesses.test_plans"""

from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from businesses.models import Business, BusinessUsage
from businesses.plans import (
    PlanLimitReached,
    consume_ai_photos,
    expire_if_due,
    plan_def,
    plan_summary,
    start_trial,
)

GOOD = {
    "name": "Asha",
    "business_name": "Asha Cafe",
    "password": "Strong-Pass-123",
    "consent": True,
}


class PlanTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = User.objects.create_user(
            mobile="9100000301", name="Owner", password="x-Pass-1"
        )
        self.business = create_business(user=self.owner, name="Plan Cafe")
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def set_plan(self, plan):
        self.business.plan = plan
        self.business.save(update_fields=["plan"])

    # --- the launch trial -------------------------------------------------------------------
    def test_signup_starts_a_three_month_growth_trial(self):
        res = APIClient().post(
            "/api/v1/auth/signup/", {**GOOD, "mobile": "9100000302"}, format="json"
        )
        self.assertEqual(res.status_code, 201, res.content)
        biz = Business.objects.get(created_by__mobile="9100000302")
        self.assertEqual((biz.plan, biz.price_tier, biz.is_trial), ("growth", "launch", True))
        days = (biz.plan_ends_at - biz.plan_started_at).days
        self.assertTrue(88 <= days <= 92, days)

    def test_existing_style_business_is_free_until_set_by_hand(self):
        self.assertEqual(self.business.plan, "free")

    def test_trial_ends_into_free(self):
        start_trial(self.business, now=timezone.now() - timedelta(days=100))
        self.assertTrue(self.business.is_trial)
        self.assertEqual(plan_def(self.business).key, "free")
        self.business.refresh_from_db()
        self.assertEqual((self.business.plan, self.business.is_trial), ("free", False))
        self.assertIsNone(self.business.plan_ends_at)

    def test_running_trial_is_left_alone(self):
        start_trial(self.business)
        self.assertFalse(expire_if_due(self.business))
        self.assertEqual(plan_def(self.business).key, "growth")

    def test_admin_can_move_a_trial_to_pro(self):
        start_trial(self.business)
        self.set_plan("pro")
        self.assertEqual(plan_def(self.business).key, "pro")
        self.assertTrue(self.business.is_trial)

    def test_pro_trial_also_ends_into_free(self):
        start_trial(self.business, now=timezone.now() - timedelta(days=100), plan="pro")
        self.assertEqual(plan_def(self.business).key, "free")

    # --- AI photos --------------------------------------------------------------------------
    def test_free_has_no_ai_photos(self):
        with self.assertRaises(PlanLimitReached):
            consume_ai_photos(self.business, 1)

    def test_growth_allows_sixty_then_blocks_with_a_clear_message(self):
        self.set_plan("growth")
        consume_ai_photos(self.business, 60)
        with self.assertRaises(PlanLimitReached) as ctx:
            consume_ai_photos(self.business, 1)
        message = str(ctx.exception.detail)
        self.assertIn("60 photo readings", message)
        self.assertIn("Upgrade to Pro", message)
        self.assertIn("wait until 1 ", message)

    def test_usage_is_per_month_and_shown_in_the_summary(self):
        self.set_plan("growth")
        consume_ai_photos(self.business, 3)
        summary = plan_summary(self.business)
        self.assertEqual(summary["usage"]["ai_photos_used"], 3)
        self.assertEqual(summary["limits"]["ai_photos"], 60)
        self.assertEqual(BusinessUsage.objects.filter(business=self.business).count(), 1)

    def test_the_plan_api_gives_the_sales_whatsapp_number(self):
        # +91 95358 76464 is the Cloud API bill sender and can't take chats, so "Talk to us" must
        # use the sales number (the app opens wa.me/<this>).
        res = self.client.get("/api/v1/me/")
        self.assertEqual(res.status_code, 200, res.content)
        plan = res.json()["businesses"][0]["plan"]
        self.assertEqual(plan["contact_whatsapp"], "918867464747")

    # --- the gates --------------------------------------------------------------------------
    def test_free_team_is_owner_plus_two(self):
        url = f"/api/v1/businesses/{self.business.id}/team/"
        for i in range(2):
            body = {"mobile": f"91000004{i:02d}", "role": "helper", "name": "H", "secret": "4827"}
            self.assertEqual(self.client.post(url, body, format="json").status_code, 201)
        body = {"mobile": "9100000499", "role": "helper", "name": "H", "secret": "4827"}
        res = self.client.post(url, body, format="json")
        self.assertEqual(res.status_code, 403)
        self.assertIn("team members", res.json()["error"]["message"])

    def test_alerts_are_locked_on_free_and_open_on_growth(self):
        url = f"/api/v1/businesses/{self.business.id}/alerts/"
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["locked"])
        self.set_plan("growth")
        self.assertNotIn("locked", self.client.get(url).json())

    def test_kitchen_switch_needs_growth(self):
        url = f"/api/v1/businesses/{self.business.id}/settings/"
        res = self.client.patch(url, {"kitchen_tokens_enabled": True}, format="json")
        self.assertEqual(res.status_code, 403)
        self.set_plan("growth")
        res = self.client.patch(url, {"kitchen_tokens_enabled": True}, format="json")
        self.assertEqual(res.status_code, 200, res.content)

    def test_business_payload_carries_the_plan(self):
        res = self.client.get("/api/v1/me/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["businesses"][0]["plan"]["plan"], "free")
