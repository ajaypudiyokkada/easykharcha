"""Automatic WhatsApp bills: the public bill page, queueing, sending (Meta mocked), the monthly
limit and the status webhook. Run with: python manage.py test whatsapp"""

import hashlib
import hmac
import json
import urllib.error
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from businesses.models import Business, BusinessSettings, BusinessUsage
from businesses.plans import month_start
from invoices.models import Invoice, InvoiceStatus
from stock.models import SellItem
from whatsapp import client
from whatsapp.service import apply_status, send_queued, to_wa_number

SECRET = "app-secret"
WA = {
    "WA_TOKEN": "tok-123",
    "WA_PHONE_NUMBER_ID": "555",
    "WA_WABA_ID": "777",
    "WA_VERIFY_TOKEN": "verify-me",
    "WA_APP_SECRET": SECRET,
}


@override_settings(**WA)
class WhatsAppBillTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100007000", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Wing Co", business_type="cafe")
        self.set_plan("growth")
        self.item = SellItem.objects.create(
            business=self.business,
            name="Wings",
            selling_price=Decimal("450"),
            created_by=self.owner,
        )
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"
        self.n = 0

    def set_plan(self, plan, override=False):
        Business.objects.filter(pk=self.business.pk).update(plan=plan, whatsapp_override=override)
        self.business.refresh_from_db()

    def switch(self, on=True):
        BusinessSettings.objects.filter(business=self.business).update(whatsapp_auto_bills=on)

    def bill(self, phone="9876543210", **extra):
        self.n += 1
        body = {
            "sale_date": timezone.localdate().isoformat(),
            "lines": [{"sell_item": self.item.id, "quantity": "1", "rate": "450"}],
            "idempotency_key": f"wa{self.n}",
            "payment": {"lines": [{"mode": "cash", "amount": "450"}]},
        }
        if phone:
            body.update({"customer_name": "Meera", "customer_phone": phone})
        body.update(extra)
        res = self.api.post(self.base + "invoices/", body, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        return res.json()

    # ---- the public bill page -------------------------------------------------------------
    def test_the_token_page_shows_the_bill_without_signing_in(self):
        data = self.bill()
        invoice = Invoice.objects.get(pk=data["id"])
        self.assertGreaterEqual(len(invoice.public_token), 32)
        res = APIClient().get(f"/api/v1/public/bills/{invoice.public_token}/")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["business"]["name"], "Wing Co")
        self.assertEqual(body["invoice"]["number"], invoice.number)
        self.assertEqual(body["invoice"]["total"], "450.00")
        self.assertEqual(body["invoice"]["lines"][0]["name"], "Wings")
        self.assertFalse(body["voided"])
        self.assertIn("noindex", res["X-Robots-Tag"])
        text = json.dumps(body)
        self.assertNotIn("Meera", text)
        self.assertNotIn("9876543210", text)

    def test_an_unknown_token_is_a_404(self):
        res = APIClient().get("/api/v1/public/bills/not-a-real-token/")
        self.assertEqual(res.status_code, 404)

    def test_a_voided_bill_still_opens_and_says_so(self):
        data = self.bill()
        invoice = Invoice.objects.get(pk=data["id"])
        Invoice.objects.filter(pk=invoice.pk).update(status=InvoiceStatus.VOID)
        res = APIClient().get(f"/api/v1/public/bills/{invoice.public_token}/")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["voided"])

    def test_every_invoice_gets_its_own_token(self):
        a, b = self.bill(), self.bill()
        tokens = set(
            Invoice.objects.filter(pk__in=[a["id"], b["id"]]).values_list("public_token", flat=True)
        )
        self.assertEqual(len(tokens), 2)

    # ---- when a bill is queued ------------------------------------------------------------
    def test_queued_only_with_a_phone_and_the_switch_on(self):
        self.assertEqual(self.bill()["wa_status"], "")  # switch off
        self.switch(True)
        self.assertEqual(self.bill(phone=None)["wa_status"], "")  # no phone
        self.assertEqual(self.bill()["wa_status"], "queued")

    def test_a_plan_without_whatsapp_does_not_queue_unless_the_admin_override_is_on(self):
        self.switch(True)
        self.set_plan("free")
        self.assertEqual(self.bill()["wa_status"], "")
        self.set_plan("free", override=True)
        self.assertEqual(self.bill()["wa_status"], "queued")

    def test_an_unmarked_bill_is_not_queued_twice(self):
        self.switch(True)
        data = self.bill()
        invoice = Invoice.objects.get(pk=data["id"])
        from whatsapp.service import queue_bill

        invoice.wa_status = ""
        self.assertTrue(queue_bill(invoice))
        self.assertFalse(queue_bill(invoice))

    def test_phone_forms(self):
        for raw in ("+919876543210", "9876543210", "09876543210", "919876543210"):
            self.assertEqual(to_wa_number(raw), "919876543210")
        for raw in ("", "12345", "5876543210", "+14155552671"):
            self.assertIsNone(to_wa_number(raw))

    # ---- sending --------------------------------------------------------------------------
    def queued(self):
        self.switch(True)
        return Invoice.objects.get(pk=self.bill()["id"])

    def used(self):
        row = BusinessUsage.objects.filter(
            business=self.business, month=month_start(self.business)
        ).first()
        return row.whatsapp_bills_sent if row else 0

    def test_the_worker_sends_the_template_and_counts_it(self):
        invoice = self.queued()
        with mock.patch.object(
            client, "post_json", return_value={"messages": [{"id": "wamid.A"}]}
        ) as post:
            self.assertEqual(send_queued(), 1)
        url, payload = post.call_args.args
        self.assertTrue(url.endswith("/555/messages"))
        self.assertEqual(payload["to"], "919876543210")
        self.assertEqual(payload["template"]["name"], "ek_bill")
        params = payload["template"]["components"][0]["parameters"]
        self.assertEqual([p["text"] for p in params], ["Wing Co", invoice.number, "450"])
        button = payload["template"]["components"][1]
        self.assertEqual(button["parameters"][0]["text"], invoice.public_token)
        invoice.refresh_from_db()
        self.assertEqual((invoice.wa_status, invoice.wa_message_id), ("sent", "wamid.A"))
        self.assertEqual(self.used(), 1)

    def test_the_monthly_limit_is_respected(self):
        invoice = self.queued()
        BusinessUsage.objects.create(
            business=self.business, month=month_start(self.business), whatsapp_bills_sent=500
        )
        with mock.patch.object(client, "post_json") as post:
            send_queued()
        post.assert_not_called()
        invoice.refresh_from_db()
        self.assertEqual(invoice.wa_status, "failed")
        self.assertIn("limit", invoice.wa_error)
        self.assertEqual(self.used(), 500)

    def test_a_refused_send_fails_and_gives_the_count_back(self):
        invoice = self.queued()
        error = client.WhatsAppError("WhatsApp refused it (131026): Message undeliverable")
        with mock.patch.object(client, "post_json", side_effect=error):
            send_queued()
        invoice.refresh_from_db()
        self.assertEqual(invoice.wa_status, "failed")
        self.assertIn("131026", invoice.wa_error)
        self.assertEqual(self.used(), 0)

    def test_a_network_problem_is_retried_then_fails(self):
        invoice = self.queued()
        error = client.WhatsAppError("Could not reach WhatsApp.", retry=True)
        with mock.patch.object(client, "post_json", side_effect=error):
            send_queued()
            invoice.refresh_from_db()
            self.assertEqual((invoice.wa_status, invoice.wa_attempts), ("queued", 1))
            send_queued()
            send_queued()
        invoice.refresh_from_db()
        self.assertEqual(invoice.wa_status, "failed")
        self.assertEqual(self.used(), 0)

    def test_the_token_never_appears_in_an_error(self):
        http = urllib.error.HTTPError("u", 400, "bad", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=http):
            with self.assertRaises(client.WhatsAppError) as caught:
                client.get_json("https://graph.facebook.com/v21.0/x")
        self.assertNotIn("tok-123", caught.exception.message)

    # ---- the webhook ----------------------------------------------------------------------
    def post_webhook(self, payload, secret=SECRET, signed=True):
        body = json.dumps(payload).encode()
        headers = {}
        if signed:
            digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
            headers["HTTP_X_HUB_SIGNATURE_256"] = f"sha256={digest}"
        return APIClient().generic(
            "POST", "/api/v1/whatsapp/webhook/", body, content_type="application/json", **headers
        )

    @staticmethod
    def status_payload(message_id, status, error=None):
        row = {"id": message_id, "status": status}
        if error:
            row["errors"] = [{"title": error}]
        return {"entry": [{"changes": [{"value": {"statuses": [row]}}]}]}

    def sent_invoice(self):
        invoice = self.queued()
        with mock.patch.object(client, "post_json", return_value={"messages": [{"id": "wamid.B"}]}):
            send_queued()
        invoice.refresh_from_db()
        return invoice

    def test_the_webhook_updates_the_status(self):
        invoice = self.sent_invoice()
        self.assertEqual(
            self.post_webhook(self.status_payload("wamid.B", "delivered")).status_code, 200
        )
        invoice.refresh_from_db()
        self.assertEqual(invoice.wa_status, "delivered")
        self.post_webhook(self.status_payload("wamid.B", "read"))
        invoice.refresh_from_db()
        self.assertEqual(invoice.wa_status, "read")
        # an older callback never moves a bill backwards, and a late failure is ignored
        self.post_webhook(self.status_payload("wamid.B", "sent"))
        self.post_webhook(self.status_payload("wamid.B", "failed", "late"))
        invoice.refresh_from_db()
        self.assertEqual(invoice.wa_status, "read")

    def test_a_failed_callback_marks_the_bill_failed(self):
        invoice = self.sent_invoice()
        self.post_webhook(self.status_payload("wamid.B", "failed", "Not on WhatsApp"))
        invoice.refresh_from_db()
        self.assertEqual((invoice.wa_status, invoice.wa_error), ("failed", "Not on WhatsApp"))

    def test_a_bad_signature_is_403_and_changes_nothing(self):
        invoice = self.sent_invoice()
        res = self.post_webhook(self.status_payload("wamid.B", "delivered"), secret="wrong")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(
            self.post_webhook(
                self.status_payload("wamid.B", "delivered"), signed=False
            ).status_code,
            403,
        )
        invoice.refresh_from_db()
        self.assertEqual(invoice.wa_status, "sent")

    @override_settings(WA_APP_SECRET="")
    def test_without_a_secret_configured_the_webhook_refuses_everything(self):
        res = self.post_webhook(self.status_payload("x", "sent"), secret="")
        self.assertEqual(res.status_code, 403)

    def test_the_verification_handshake(self):
        url = "/api/v1/whatsapp/webhook/"
        ok = APIClient().get(
            url, {"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "1234"}
        )
        self.assertEqual((ok.status_code, ok.content), (200, b"1234"))
        bad = APIClient().get(
            url, {"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "1"}
        )
        self.assertEqual(bad.status_code, 403)

    def test_apply_status_ignores_an_unknown_message(self):
        self.assertFalse(apply_status("wamid.none", "delivered"))

    # ---- the setting ----------------------------------------------------------------------
    def test_only_the_owner_on_a_plan_with_it_can_switch_it_on(self):
        url = self.base + "settings/"
        self.set_plan("free")
        res = self.api.patch(url, {"whatsapp_auto_bills": True}, format="json")
        self.assertEqual(res.status_code, 403, res.content)
        self.set_plan("growth")
        res = self.api.patch(url, {"whatsapp_auto_bills": True}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(res.json()["whatsapp_auto_bills"])
        self.assertTrue(res.json()["whatsapp_available"])
        # switching off always works, even after a downgrade
        self.set_plan("free")
        res = self.api.patch(url, {"whatsapp_auto_bills": False}, format="json")
        self.assertEqual(res.status_code, 200)
