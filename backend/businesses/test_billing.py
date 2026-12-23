"""Billing states: trial -> grace -> read-only, paid, the sales emails, and the read-only block.
Run with: python manage.py test businesses.test_billing"""

from datetime import date, timedelta
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.billing import (
    advance,
    billing_info,
    extend_trial,
    mark_as_paid,
    read_only_message,
    run_billing_cycle,
    send_outbox,
)
from businesses.creation import create_business
from businesses.models import Business, OutboxEmail
from businesses.plans import plan_def, start_trial

GOOD = {
    "name": "Asha",
    "business_name": "Asha Cafe",
    "password": "Strong-Pass-123",
    "consent": True,
}


class BillingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = User.objects.create_user(
            mobile="9100000401", name="Owner", password="x-Pass-1"
        )
        self.business = create_business(user=self.owner, name="Bill Cafe", city="Pune")
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"

    def trial_ended(self, days_ago):
        """A trial that ended exactly `days_ago` days ago."""
        start_trial(self.business)
        self.business.plan_ends_at = timezone.now() - timedelta(days=days_ago)
        self.business.save(update_fields=["plan_ends_at"])

    def state(self):
        self.business.refresh_from_db()
        return self.business.billing_status

    # ---- signup -----------------------------------------------------------------------------
    def test_a_new_signup_is_a_growth_trial_and_sales_is_emailed(self):
        res = APIClient().post(
            "/api/v1/auth/signup/",
            {**GOOD, "mobile": "9100000402", "plan_interest": "pro"},
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        biz = Business.objects.get(created_by__mobile="9100000402")
        self.assertEqual((biz.plan, biz.billing_status, biz.is_trial), ("growth", "trial", True))
        days = (biz.plan_ends_at - biz.plan_started_at).days
        self.assertTrue(88 <= days <= 92, days)
        self.assertEqual(biz.plan_interest, "pro")
        mail = OutboxEmail.objects.get(subject="New signup: Asha Cafe")
        self.assertEqual((mail.to, mail.status), ("sales@easykharcha.com", "queued"))
        for text in ("Asha", "9100000402", "Growth", "Trial ends", "/businesses/business/"):
            self.assertIn(text, mail.body)

    def test_an_odd_plan_interest_is_ignored(self):
        APIClient().post(
            "/api/v1/auth/signup/",
            {**GOOD, "mobile": "9100000403", "plan_interest": "free"},
            format="json",
        )
        self.assertEqual(Business.objects.get(created_by__mobile="9100000403").plan_interest, "")

    # ---- the state machine ------------------------------------------------------------------
    def test_a_running_trial_is_left_alone(self):
        start_trial(self.business)
        self.assertFalse(advance(self.business))
        self.assertEqual(self.state(), "trial")
        self.assertEqual(plan_def(self.business).key, "growth")

    def test_a_trial_that_ends_goes_to_grace_and_everything_still_works(self):
        self.trial_ended(days_ago=2)
        self.assertEqual(plan_def(self.business).key, "growth")
        self.assertEqual(self.state(), "grace")
        info = billing_info(self.business)
        self.assertEqual(info["banner"], "grace")
        self.assertFalse(info["read_only"])
        res = self.client.patch(self.base + "settings/", {"target_cost_pct": "30"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        plan = self.client.get("/api/v1/me/").json()["businesses"][0]["plan"]
        self.assertEqual(plan["billing"]["banner"], "grace")

    def test_grace_ends_after_seven_days_in_read_only(self):
        self.trial_ended(days_ago=6)
        advance(self.business)
        self.assertEqual(self.state(), "grace")
        self.business.period_ended_at -= timedelta(days=2)  # now 8 days since the end
        self.business.save(update_fields=["period_ended_at"])
        advance(self.business)
        self.assertEqual(self.state(), "read_only")

    def test_a_trial_long_over_goes_straight_to_read_only(self):
        self.trial_ended(days_ago=30)
        advance(self.business)
        self.assertEqual(self.state(), "read_only")

    def test_the_banner_turns_amber_in_the_last_14_days_of_a_trial(self):
        start_trial(self.business)
        self.business.plan_ends_at = timezone.now() + timedelta(days=9, hours=2)
        info = billing_info(self.business)
        self.assertEqual(info["banner"], "trial_ending")
        self.assertEqual(info["days_left"], 10)
        start_trial(self.business)
        self.assertIsNone(billing_info(self.business)["banner"])

    def test_entering_grace_emails_sales_once(self):
        self.trial_ended(days_ago=2)
        advance(self.business)
        advance(self.business)
        subjects = list(OutboxEmail.objects.values_list("subject", flat=True))
        self.assertEqual(sum("Payment due" in s for s in subjects), 1)

    def test_paid_until_passing_goes_to_grace(self):
        mark_as_paid(self.business, plan="pro", paid_until=date.today() - timedelta(days=1))
        self.assertEqual(self.state(), "paid")  # not advanced yet
        advance(self.business)
        self.assertEqual(self.state(), "grace")
        self.assertEqual(self.business.plan, "pro")

    def test_the_grace_banner_says_whether_a_trial_or_a_paid_plan_ended(self):
        self.trial_ended(days_ago=2)
        self.assertEqual(billing_info(self.business)["ended_kind"], "trial")
        mark_as_paid(self.business, plan="growth", paid_until=date.today() - timedelta(days=2))
        info = billing_info(self.business)
        self.assertEqual((info["status"], info["ended_kind"]), ("grace", "paid"))

    def test_paid_with_no_end_date_never_expires(self):
        mark_as_paid(self.business, plan="growth", paid_until=None, note="Bank transfer 12 Jan")
        self.assertFalse(advance(self.business, now=timezone.now() + timedelta(days=4000)))
        self.assertEqual(self.business.payment_note, "Bank transfer 12 Jan")

    def test_the_daily_cycle_moves_the_ones_that_ended(self):
        self.trial_ended(days_ago=2)
        self.assertEqual(run_billing_cycle(), 1)
        self.assertEqual(self.state(), "grace")

    def test_extend_trial_adds_seven_days_and_revives_a_business_in_grace(self):
        self.trial_ended(days_ago=2)
        advance(self.business)
        self.assertEqual(self.state(), "grace")
        self.assertTrue(extend_trial(self.business, days=7))
        self.assertEqual(self.state(), "trial")
        mark_as_paid(self.business, plan="growth", paid_until=None)
        self.assertFalse(extend_trial(self.business))

    # ---- read-only --------------------------------------------------------------------------
    def make_read_only(self):
        self.trial_ended(days_ago=30)
        advance(self.business)
        self.assertEqual(self.state(), "read_only")

    WRITES = [
        ("post", "invoices/"),
        ("post", "orders/"),
        ("post", "purchases/"),
        ("post", "counts/"),
        ("post", "wastage/"),
        ("post", "sell-items/"),
        ("post", "stock-items/"),
        ("patch", "settings/"),
        ("post", "team/"),
        ("post", "ai/menu-scans/"),
    ]
    READS = [
        "invoices/",
        "purchases/",
        "wastage/",
        "sell-items/",
        "stock-items/",
        "settings/",
        "team/",
        "reports/summary/",
        "alerts/",
        "today/",
    ]

    def test_read_only_refuses_every_write_with_a_402_and_nothing_else(self):
        self.make_read_only()
        for method, path in self.WRITES:
            res = getattr(self.client, method)(self.base + path, {}, format="json")
            self.assertEqual(res.status_code, 402, (method, path, res.content))
            error = res.json()["error"]
            self.assertEqual(error["code"], "read_only")
            self.assertEqual(error["message"], read_only_message())
            self.assertIn("+91 88674 64747", error["message"])
            self.assertIn("sales@easykharcha.com", error["message"])
        for path in self.READS:
            res = self.client.get(self.base + path)
            self.assertEqual(res.status_code, 200, (path, res.content))
        me = self.client.get("/api/v1/me/")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["businesses"][0]["plan"]["billing"]["banner"], "read_only")

    def test_signing_in_still_works_in_read_only(self):
        self.make_read_only()
        res = APIClient().post(
            "/api/v1/auth/login/", {"mobile": "9100000401", "secret": "x-Pass-1"}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.content)

    def test_mark_as_paid_makes_writes_work_again(self):
        self.make_read_only()
        self.assertEqual(
            self.client.post(self.base + "wastage/", {}, format="json").status_code, 402
        )
        mark_as_paid(self.business, plan="growth", paid_until=date.today() + timedelta(days=30))
        res = self.client.post(self.base + "wastage/", {}, format="json")
        self.assertNotEqual(res.status_code, 402)
        self.assertEqual(res.status_code, 400)  # now it is just an empty form

    # ---- email ------------------------------------------------------------------------------
    @override_settings(EMAIL_HOST="")
    def test_without_an_email_server_the_email_is_logged_and_skipped(self):
        start_trial(self.business)
        from businesses.billing import queue_signup_email

        queue_signup_email(self.business)
        self.assertEqual(send_outbox(), 1)
        self.assertEqual(OutboxEmail.objects.get().status, "skipped")

    @override_settings(EMAIL_HOST="smtp.example.com")
    def test_with_an_email_server_it_is_sent_and_a_failure_never_raises(self):
        start_trial(self.business)
        from businesses.billing import queue_signup_email

        queue_signup_email(self.business)
        with mock.patch("businesses.billing.send_mail", return_value=1) as sent:
            send_outbox()
        self.assertEqual(sent.call_args.args[3], ["sales@easykharcha.com"])
        self.assertEqual(OutboxEmail.objects.get().status, "sent")
        queue_signup_email(self.business)
        with mock.patch("businesses.billing.send_mail", side_effect=OSError("down")):
            send_outbox()
        row = OutboxEmail.objects.filter(status="queued").get()
        self.assertEqual(row.attempts, 1)

    # ---- admin ------------------------------------------------------------------------------
    def admin_client(self):
        staff = User.objects.create_superuser(
            mobile="9100000499", name="Staff", password="x-Pass-1"
        )
        from django.test import Client

        client = Client()
        client.force_login(staff)
        return client

    def test_admin_mark_as_paid_and_extend_trial_actions(self):
        self.trial_ended(days_ago=2)
        advance(self.business)
        client = self.admin_client()
        url = reverse("admin:businesses_business_changelist")
        data = {"action": "mark_as_paid", "_selected_action": [self.business.pk]}
        page = client.post(url, data)
        self.assertEqual(page.status_code, 200)  # the form asks plan / paid until / note
        self.assertContains(page, "Mark as paid")
        done = client.post(
            url,
            {**data, "apply": "1", "plan": "pro", "paid_until": "2027-06-30", "note": "UPI ref 99"},
        )
        self.assertEqual(done.status_code, 302)
        self.business.refresh_from_db()
        self.assertEqual(
            (
                self.business.billing_status,
                self.business.plan,
                self.business.paid_until,
                self.business.payment_note,
            ),
            ("paid", "pro", date(2027, 6, 30), "UPI ref 99"),
        )
        self.trial_ended(days_ago=2)
        client.post(url, {"action": "extend_trial_7_days", "_selected_action": [self.business.pk]})
        self.business.refresh_from_db()
        self.assertEqual(self.business.billing_status, "trial")

    def test_the_pending_payment_filter_lists_trials_and_grace(self):
        self.trial_ended(days_ago=2)
        other = create_business(user=self.owner, name="Paid Cafe")
        mark_as_paid(other, plan="growth", paid_until=None)
        client = self.admin_client()
        url = reverse("admin:businesses_business_changelist")
        page = client.get(url, {"pending": "yes"})
        self.assertContains(page, "Bill Cafe")
        self.assertNotContains(page, "Paid Cafe")
