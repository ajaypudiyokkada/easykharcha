"""Step P2: balance due (part-paid invoices) and Record payment. Run with:
python manage.py test invoices.test_balance_due"""

from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from businesses.models import Business
from invoices.models import Invoice, InvoicePayment
from stock.models import SellItem

PHONE = "9876543210"


class BalanceDueTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100005000", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Due Cafe", business_type="cafe")
        Business.objects.filter(pk=self.business.pk).update(plan="pro")  # Pricing step 1: Kitchen
        self.business.refresh_from_db()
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

    def create(self, payment=None, customer=True, expect=201, key=None, quantity="1"):
        self.n += 1
        body = {
            "sale_date": self.today,
            "lines": [{"sell_item": self.item.id, "quantity": quantity, "rate": "635"}],
            "idempotency_key": key or f"k{self.n}",
        }
        if customer:
            body.update({"customer_name": "Meera", "customer_phone": PHONE})
        if payment is not None:
            body["payment"] = payment
        res = self.api.post(self.base + "invoices/", body, format="json")
        self.assertEqual(res.status_code, expect, res.content)
        return res.json()

    def part(self, amount="300", **kw):
        return self.create({"lines": [{"mode": "cash", "amount": amount}]}, **kw)

    def pay(self, invoice, body, expect=201):
        res = self.api.post(self.base + f"invoices/{invoice['id']}/payments/", body, format="json")
        self.assertEqual(res.status_code, expect, res.content)
        return res.json()

    def test_a_part_paid_bill_needs_the_customer_name_and_phone(self):
        before = Invoice.objects.count()
        res = self.api.post(
            self.base + "invoices/",
            {
                "sale_date": self.today,
                "lines": [{"sell_item": self.item.id, "quantity": "1", "rate": "635"}],
                "payment": {"lines": [{"mode": "cash", "amount": "300"}]},
            },
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        errors = res.json()["field_errors"]
        self.assertEqual(sorted(errors), ["customer_name", "customer_phone"])
        self.assertEqual(Invoice.objects.count(), before)  # nothing written
        data = self.part()
        self.assertEqual(
            (data["payment_status"], data["balance_due"], data["paid_total"]),
            ("part_paid", "335.00", "300.00"),
        )

    def test_never_more_than_the_total(self):
        res = self.create({"lines": [{"mode": "cash", "amount": "700"}]}, expect=400)
        self.assertIn("more than the bill total", res["error"]["message"])

    def test_record_payment_cannot_exceed_the_balance_and_status_moves_to_paid(self):
        invoice = self.part()
        too_much = self.pay(invoice, {"mode": "upi", "amount": "400"}, expect=400)
        self.assertIn("balance due of ₹335", too_much["error"]["message"])

        partial = self.pay(invoice, {"mode": "upi", "amount": "100"})
        self.assertEqual(
            (partial["payment_status"], partial["balance_due"]), ("part_paid", "235.00")
        )

        done = self.pay(
            invoice,
            {"mode": "cash", "amount": "235", "cash_received": "500", "payer_name": "Meera"},
        )
        self.assertEqual((done["payment_status"], done["balance_due"]), ("paid", "0.00"))
        self.assertIsNotNone(done["paid_at"])
        last = done["payments"][-1]
        self.assertEqual((last["cash_received"], last["change_given"]), ("500.00", "265.00"))
        # Nothing more to pay.
        self.pay(invoice, {"mode": "cash", "amount": "1"}, expect=400)

    def test_retry_with_the_same_key_makes_no_duplicate_line(self):
        invoice = self.part()
        body = {"mode": "upi", "amount": "100", "idempotency_key": "attempt-1"}
        first = self.pay(invoice, body, expect=201)
        again = self.pay(invoice, body, expect=200)
        self.assertEqual(len(first["payments"]), len(again["payments"]))
        self.assertEqual(InvoicePayment.objects.filter(invoice_id=invoice["id"]).count(), 2)
        self.assertEqual(again["balance_due"], "235.00")

    def test_unpaid_is_still_allowed_and_owes_the_whole_total(self):
        unpaid = self.create(None, customer=False)
        self.assertEqual((unpaid["payment_status"], unpaid["balance_due"]), ("unpaid", "635.00"))
        # Record payment on an unpaid bill makes it part paid.
        data = self.pay(unpaid, {"mode": "upi", "amount": "35"})
        self.assertEqual((data["payment_status"], data["balance_due"]), ("part_paid", "600.00"))

    def test_old_fully_paid_behaviour_is_unchanged(self):
        data = self.create({"mode": "upi"}, customer=False)
        self.assertEqual((data["payment_status"], data["balance_due"]), ("paid", "0.00"))

    def test_dues_outstanding_filter_revenue_and_void(self):
        part = self.part()  # owes 335
        self.create({"lines": [{"mode": "upi", "amount": "635"}]})  # paid
        unpaid = self.create(None, customer=False)  # owes 635
        day = self.api.get(self.base + f"sales/day/?date={self.today}").json()
        summary = day["summary"]
        self.assertEqual(Decimal(summary["dues_outstanding"]), Decimal("970"))
        # Revenue still counts every full invoice total on its sale date.
        self.assertEqual(Decimal(summary["sales_total"]), Decimal("1905"))
        # Collected money counts lines on the day they were recorded.
        self.assertEqual(summary["payments_by_mode"], {"cash": "300.00", "upi": "635.00"})
        self.assertEqual(
            {o["id"]: o["balance_due"] for o in day["orders"] if o["kind"] == "invoice"}[
                part["id"]
            ],
            "335.00",
        )

        dues = self.api.get(self.base + "invoices/?dues=1").json()["results"]
        self.assertEqual({row["id"] for row in dues}, {part["id"], unpaid["id"]})

        # Voiding keeps the lines for the record and removes the balance from the dues.
        void = self.api.post(
            self.base + f"invoices/{part['id']}/void/", {"reason": "x"}, format="json"
        )
        self.assertEqual(void.status_code, 200, void.content)
        voided = void.json()
        self.assertEqual(len(voided["payments"]), 1)
        self.assertEqual(voided["balance_due"], "0.00")
        after = self.api.get(self.base + f"sales/day/?date={self.today}").json()["summary"]
        self.assertEqual(Decimal(after["dues_outstanding"]), Decimal("635"))

    def test_a_payment_recorded_on_a_later_day_counts_on_that_day(self):
        invoice = self.part()
        self.pay(invoice, {"mode": "upi", "amount": "100"})
        line = InvoicePayment.objects.filter(invoice_id=invoice["id"], mode="upi").get()
        yesterday = timezone.now() - timezone.timedelta(days=1)
        InvoicePayment.objects.filter(id=line.id).update(created_at=yesterday)
        summary = self.api.get(self.base + f"sales/day/?date={self.today}").json()["summary"]
        self.assertEqual(summary["payments_by_mode"], {"cash": "300.00"})

    def test_a_prepaid_order_still_needs_full_payment(self):
        row = self.business.settings
        row.kitchen_tokens_enabled = True
        row.save(update_fields=["kitchen_tokens_enabled"])
        body = {
            "label": "Counter",
            "order_type": "takeaway",
            "items": [{"sell_item": self.item.id, "quantity": "1"}],
            "customer_name": "Meera",
            "customer_phone": PHONE,
            "payment": {"lines": [{"mode": "cash", "amount": "300"}]},
            "idempotency_key": "order-1",
        }
        res = self.api.post(self.base + "orders/prepaid/", body, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("add up to the bill total", res.content.decode())
        self.assertEqual(Invoice.objects.count(), 0)  # no invoice, no token
        body["payment"] = {"lines": [{"mode": "cash", "amount": "635"}]}
        body["idempotency_key"] = "order-2"
        self.assertEqual(
            self.api.post(self.base + "orders/prepaid/", body, format="json").status_code, 201
        )

    def test_the_mark_paid_button_settles_the_balance(self):
        invoice = self.part()
        res = self.api.post(
            self.base + f"invoices/{invoice['id']}/mark-paid/", {"mode": "upi"}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()
        self.assertEqual((data["payment_status"], data["balance_due"]), ("paid", "0.00"))
        self.assertEqual([p["amount"] for p in data["payments"]], ["300.00", "335.00"])
