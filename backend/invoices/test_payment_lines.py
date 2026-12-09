"""Step P1: payment lines (split payment, cash received and change, tips). Run with:
python manage.py test invoices.test_payment_lines"""

import importlib
from decimal import Decimal

from django.apps import apps
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from invoices.models import Invoice, InvoicePayment, InvoiceSequence
from stock.models import SellItem


class PaymentLineTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100004000", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Pay Cafe", business_type="cafe")
        self.item = SellItem.objects.create(
            business=self.business,
            name="Thali",
            selling_price=Decimal("635"),
            created_by=self.owner,
        )
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"
        self.today = timezone.localdate().isoformat()
        self.n = 0

    def invoice(self, payment=None, key=None, expect=201):
        self.n += 1
        body = {
            "sale_date": self.today,
            "lines": [{"sell_item": self.item.id, "quantity": "1", "rate": "635"}],
            "idempotency_key": key or f"k{self.n}",
        }
        if payment is not None:
            body["payment"] = payment
        res = self.api.post(self.base + "invoices/", body, format="json")
        self.assertEqual(res.status_code, expect, res.content)
        return res.json()

    def test_old_single_mode_body_is_one_line_for_the_total(self):
        data = self.invoice({"mode": "upi"})
        self.assertEqual(data["payment_mode"], "upi")
        self.assertEqual([(p["mode"], p["amount"]) for p in data["payments"]], [("upi", "635.00")])
        row = Invoice.objects.get(id=data["id"])
        self.assertEqual(row.payment_mode, "")  # the legacy column is no longer written

    def test_split_cash_and_upi_with_change_and_names(self):
        data = self.invoice(
            {
                "lines": [
                    {
                        "mode": "cash",
                        "amount": "300",
                        "cash_received": "500",
                        "payer_name": "Asha",
                    },
                    {"mode": "upi", "amount": "335"},
                ]
            }
        )
        cash, upi = data["payments"]
        self.assertEqual((cash["cash_received"], cash["change_given"]), ("500.00", "200.00"))
        self.assertEqual((cash["payer_name"], upi["amount"]), ("Asha", "335.00"))
        self.assertEqual(data["payment_mode"], "split")
        self.assertEqual(data["total"], "635.00")

    def test_lines_can_not_add_up_to_more_and_nothing_is_written(self):
        before = (
            Invoice.objects.count(),
            InvoiceSequence.objects.get().last_number if InvoiceSequence.objects.exists() else 0,
        )
        res = self.api.post(
            self.base + "invoices/",
            {
                "sale_date": self.today,
                "lines": [{"sell_item": self.item.id, "quantity": "1", "rate": "635"}],
                "idempotency_key": "short",
                "payment": {
                    "lines": [{"mode": "cash", "amount": "400"}, {"mode": "upi", "amount": "300"}]
                },
            },
            format="json",
        )
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("more than the bill total", res.content.decode())
        after = (
            Invoice.objects.count(),
            InvoiceSequence.objects.get().last_number if InvoiceSequence.objects.exists() else 0,
        )
        self.assertEqual(before, after)
        self.assertEqual(InvoicePayment.objects.count(), 0)

    def test_line_rules(self):
        for payment, text in (
            ({"lines": []}, "at least one"),
            ({"lines": [{"mode": "cash", "amount": "635", "cash_received": "600"}]}, "less than"),
            ({"lines": [{"mode": "upi", "amount": "635", "cash_received": "600"}]}, "less than"),
            ({"lines": [{"mode": "cash", "amount": "0"}]}, "amount"),
            ({"lines": [{"mode": "cash", "amount": "635", "payer_name": "x" * 41}]}, "40"),
            ({"lines": [{"mode": "wallet", "amount": "635"}]}, "how the customer paid"),
        ):
            res = self.api.post(
                self.base + "invoices/",
                {
                    "sale_date": self.today,
                    "lines": [{"sell_item": self.item.id, "quantity": "1", "rate": "635"}],
                    "payment": payment,
                },
                format="json",
            )
            self.assertEqual(res.status_code, 400, payment)
            self.assertIn(text, res.content.decode(), payment)

    def test_proof_setting_applies_per_non_cash_line(self):
        row = self.business.settings
        row.require_payment_proof = True
        row.save(update_fields=["require_payment_proof"])
        res = self.api.post(
            self.base + "invoices/",
            {
                "sale_date": self.today,
                "lines": [{"sell_item": self.item.id, "quantity": "1", "rate": "635"}],
                "payment": {
                    "lines": [{"mode": "cash", "amount": "300"}, {"mode": "upi", "amount": "335"}]
                },
            },
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("proof", res.content.decode())
        # A cash-only bill needs none.
        self.invoice({"lines": [{"mode": "cash", "amount": "635"}]})

    def test_tip_is_kept_out_of_the_total(self):
        data = self.invoice(
            {
                "lines": [{"mode": "upi", "amount": "635"}],
                "tip": {"amount": "50", "mode": "cash"},
            }
        )
        self.assertEqual(
            (data["total"], data["tip_amount"], data["tip_mode"]), ("635.00", "50.00", "cash")
        )
        self.assertEqual(data["subtotal"], "635.00")

    def test_retry_with_the_same_key_never_doubles_the_lines(self):
        payment = {"lines": [{"mode": "cash", "amount": "300"}, {"mode": "upi", "amount": "335"}]}
        first = self.invoice(payment, key="same")
        again = self.invoice(payment, key="same", expect=200)
        self.assertEqual(first["id"], again["id"])
        self.assertEqual(InvoicePayment.objects.filter(invoice_id=first["id"]).count(), 2)

    def test_mark_paid_and_unpaid(self):
        data = self.invoice(None)
        self.assertEqual(data["payments"], [])
        url = self.base + f"invoices/{data['id']}/"
        paid = self.api.post(url + "mark-paid/", {"mode": "card"}, format="json")
        self.assertEqual(paid.status_code, 200, paid.content)
        self.assertEqual(paid.json()["payment_mode"], "card")
        # The same way again is a no-op; a different way is refused.
        self.assertEqual(
            self.api.post(url + "mark-paid/", {"mode": "card"}, format="json").status_code, 200
        )
        self.assertEqual(
            self.api.post(url + "mark-paid/", {"mode": "cash"}, format="json").status_code, 409
        )
        unpaid = self.api.post(url + "mark-unpaid/", {}, format="json")
        self.assertEqual(unpaid.status_code, 200, unpaid.content)
        self.assertEqual(
            (unpaid.json()["payments"], unpaid.json()["payment_status"]), ([], "unpaid")
        )

    def test_existing_paid_invoices_get_one_line_and_unpaid_get_none(self):
        paid = self.invoice(None)
        unpaid = self.invoice(None)
        # Make `paid` look the way it did before Step P1: a mode on the invoice, no line.
        Invoice.objects.filter(id=paid["id"]).update(payment_status="paid", payment_mode="upi")
        migration = importlib.import_module("invoices.migrations.0010_backfill_payment_lines")
        migration.backfill(apps, None)
        migration.backfill(apps, None)  # twice is safe
        lines = list(InvoicePayment.objects.filter(invoice_id=paid["id"]))
        self.assertEqual([(p.mode, p.amount) for p in lines], [("upi", Decimal("635.00"))])
        self.assertEqual(InvoicePayment.objects.filter(invoice_id=unpaid["id"]).count(), 0)

    def test_sales_day_totals_by_mode_cash_kept_and_tips(self):
        self.invoice(
            {
                "lines": [
                    {"mode": "cash", "amount": "300", "cash_received": "500"},
                    {"mode": "upi", "amount": "335"},
                ],
                "tip": {"amount": "40", "mode": "upi"},
            }
        )
        self.invoice({"lines": [{"mode": "cash", "amount": "635"}]})  # no cash received noted
        day = self.api.get(self.base + f"sales/day/?date={self.today}").json()
        summary = day["summary"]
        self.assertEqual(summary["payments_by_mode"], {"cash": "935.00", "upi": "335.00"})
        self.assertEqual(Decimal(summary["cash_kept"]), Decimal("935"))
        self.assertEqual(Decimal(summary["tips_total"]), Decimal("40"))
        # Tips are not revenue.
        self.assertEqual(Decimal(summary["sales_total"]), Decimal("1270"))
        first = day["orders"][-1]
        self.assertEqual([p["mode"] for p in first["payments"]], ["cash", "upi"])
        self.assertEqual(first["payment_mode"], "split")

    def test_return_as_cash_for_a_digital_overpay_and_cash_kept(self):
        # UPI paid 700 for 635 of the bill: received 700, amount 635, change 65 (from the drawer).
        data = self.invoice({"lines": [{"mode": "upi", "amount": "635", "cash_received": "700"}]})
        line = data["payments"][0]
        self.assertEqual(
            (line["mode"], line["amount"], line["cash_received"], line["change_given"]),
            ("upi", "635.00", "700.00", "65.00"),
        )
        # And with a cash line too: cash kept = cash received on cash lines - ALL change given.
        self.invoice(
            {
                "lines": [
                    {"mode": "cash", "amount": "300", "cash_received": "500"},
                    {"mode": "upi", "amount": "335"},
                ]
            }
        )
        summary = self.api.get(self.base + f"sales/day/?date={self.today}").json()["summary"]
        # cash received 500, change 200 + 65 = 265 given back in total -> 235 kept.
        self.assertEqual(Decimal(summary["cash_kept"]), Decimal("235"))
