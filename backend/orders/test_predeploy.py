"""Step 7: the pre-deploy test round for Orders, Kitchen, Floor, Tables and the refactored invoice
core. Throwaway data only (the test database); nothing here reads real data or secrets.
Run with: python manage.py test orders.test_predeploy"""

from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.admin import delete_business_and_its_data
from businesses.creation import create_business
from businesses.gst import gstin_check_char
from businesses.models import Access, Business
from invoices.models import Invoice, StoredImage
from sales.models import Sale
from stock.models import SellItem

from .models import DiningTable, Order, OrderItem, Token

OFF = "Kitchen tokens are off for this business."


class Base(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            mobile="9100000001", name="Owner", password="x-Pass-1"
        )
        self.business = create_business(user=self.owner, name="Pre Cafe", business_type="cafe")
        Business.objects.filter(pk=self.business.pk).update(plan="pro")  # Pricing step 1
        self.business.refresh_from_db()
        self.bid = self.business.id
        self.tea = SellItem.objects.create(
            business=self.business, name="Tea", selling_price=Decimal("100"), created_by=self.owner
        )
        self.cake = SellItem.objects.create(
            business=self.business, name="Cake", selling_price=Decimal("50"), created_by=self.owner
        )
        self.api = self.client_for(self.owner)
        self.biz = f"/api/v1/businesses/{self.bid}/"
        self._n = 0

    # ---- helpers ----
    def client_for(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def member(self, role, mobile, flag=False, name=None):
        user = User.objects.create_user(mobile=mobile, name=name or role, password="1234")
        Access.objects.create(user=user, business=self.business, role=role, can_use_kitchen=flag)
        return user

    def settings_on(self, **fields):
        row = self.business.settings
        for key, value in fields.items():
            setattr(row, key, value)
        row.save(update_fields=list(fields))

    def key(self):
        self._n += 1
        return f"k-{self._n}"

    def order_body(self, **extra):
        body = {
            "label": "Counter",
            "order_type": "takeaway",
            "items": [{"sell_item": self.tea.id, "quantity": "2", "note": "no sugar"}],
            "payment": {"mode": "cash"},
            "idempotency_key": self.key(),
        }
        body.update(extra)
        return body

    def place(self, client=None, **extra):
        return (client or self.api).post(
            self.biz + "orders/prepaid/", self.order_body(**extra), format="json"
        )

    def gst_on(self, composition=False):
        base = "29ABCDE1234F1Z"
        self.settings_on(
            gst_enabled=True,
            bill_gstin=base + gstin_check_char(base),
            gst_registered_name="Pre Cafe Pvt Ltd",
            gst_state_code="29",
            gst_composition=composition,
        )

    def invoice_body(self, **extra):
        body = {
            "sale_date": timezone.localdate().isoformat(),
            "lines": [{"sell_item": self.tea.id, "quantity": "2", "rate": "100"}],
            "payment": {"mode": "cash"},
            "idempotency_key": self.key(),
        }
        body.update(extra)
        return body


class InvoiceRegressionTests(Base):
    def test_customer_bill_replay_void_and_sales_views(self):
        body = self.invoice_body(idempotency_key="inv-1")
        first = self.api.post(self.biz + "invoices/", body, format="json")
        self.assertEqual(first.status_code, 201, first.content)
        data = first.json()
        self.assertEqual(data["number"], f"EK_{self.bid}_INV-000001")
        self.assertEqual(
            (data["subtotal"], data["tax_amount"], data["total"]), ("200.00", "0.00", "200.00")
        )
        self.assertEqual(data["payment_status"], "paid")
        again = self.api.post(self.biz + "invoices/", body, format="json")
        self.assertEqual((again.status_code, again.json()["id"]), (200, data["id"]))
        self.assertEqual(Invoice.objects.count(), 1)
        self.assertEqual(Sale.objects.filter(is_deleted=False).count(), 1)

        today = timezone.localdate().isoformat()
        day = self.api.get(self.biz + f"sales/day/?date={today}").json()
        self.assertEqual(Decimal(day["summary"]["sales_total"]), Decimal("200"))
        self.assertEqual([o["kind"] for o in day["orders"]], ["invoice"])
        self.assertEqual(day["items"][0]["name"], "Tea")

        second = self.api.post(self.biz + "invoices/", self.invoice_body(), format="json")
        self.assertEqual(second.json()["number"], f"EK_{self.bid}_INV-000002")
        void = self.api.post(
            self.biz + f"invoices/{data['id']}/void/", {"reason": "test"}, format="json"
        )
        self.assertEqual(void.json()["status"], "void")
        self.assertEqual(Sale.objects.filter(is_deleted=False).count(), 1)
        day = self.api.get(self.biz + f"sales/day/?date={today}").json()
        self.assertEqual(
            Decimal(day["summary"]["sales_total"]), Decimal("200")
        )  # only the second remains
        self.assertEqual(len(day["orders"]), 1)

    def test_optional_proof_and_proof_attached(self):
        upi = self.invoice_body(payment={"mode": "upi"})
        self.assertEqual(self.api.post(self.biz + "invoices/", upi, format="json").status_code, 201)
        self.settings_on(require_payment_proof=True)
        refused = self.api.post(
            self.biz + "invoices/", self.invoice_body(payment={"mode": "upi"}), format="json"
        )
        self.assertEqual(refused.status_code, 400)
        proof = StoredImage.objects.create(
            business=self.business,
            kind="payment_proof",
            path="x.jpg",
            sha256="a" * 64,
            size=10,
            uploaded_by=self.owner,
        )
        ok = self.api.post(
            self.biz + "invoices/",
            self.invoice_body(payment={"mode": "upi", "proof_id": proof.id}),
            format="json",
        )
        self.assertEqual(ok.status_code, 201, ok.content)
        self.assertTrue(ok.json()["proof_available"])

    def test_tax_invoice_and_bill_of_supply(self):
        self.gst_on()
        tax = self.api.post(self.biz + "invoices/", self.invoice_body(), format="json")
        self.assertEqual(tax.status_code, 201, tax.content)
        t = tax.json()
        self.assertEqual(t["document_type"], "tax_invoice")
        self.assertTrue(t["gst_number"].startswith("INV/"))
        self.assertEqual(
            (t["subtotal"], t["tax_amount"], t["total"]), ("200.00", "10.00", "210.00")
        )
        self.assertEqual(Sale.objects.get().amount, Decimal("200.00"))  # sales are before tax
        self.settings_on(gst_composition=True)
        bos = self.api.post(self.biz + "invoices/", self.invoice_body(), format="json").json()
        self.assertEqual(bos["document_type"], "bill_of_supply")
        self.assertTrue(bos["gst_number"].startswith("BOS/"))
        self.assertEqual((bos["tax_amount"], bos["total"]), ("0.00", "200.00"))


class OrderFlowTests(Base):
    def test_kitchen_off_is_a_plain_403_everywhere(self):
        paths = [
            ("get", "kitchen/tokens/"),
            ("get", "kitchen/count/"),
            ("get", "kitchen/tokens/closed-today/"),
            ("get", "floor/"),
            ("get", "floor/count/"),
            ("get", "tables/"),
            ("get", "orders/1/"),
        ]
        for method, path in paths:
            res = getattr(self.api, method)(self.biz + path)
            self.assertEqual(res.status_code, 403, path)
            self.assertEqual(res.json()["error"]["message"], OFF, path)
        res = self.place()
        self.assertEqual((res.status_code, res.json()["error"]["message"]), (403, OFF))
        self.assertEqual(Order.objects.count() + Invoice.objects.count(), 0)

    def test_prepaid_rules(self):
        self.settings_on(kitchen_tokens_enabled=True)
        cash = self.place()
        self.assertEqual((cash.status_code, cash.json()["token_display"]), (201, "T-001"))
        upi = self.place(payment={"mode": "upi"})
        self.assertEqual((upi.status_code, upi.json()["token_display"]), (201, "T-002"))
        self.assertEqual(
            Order.objects.get(id=upi.json()["order_id"]).invoice.payments.get().mode, "upi"
        )
        unpaid = self.order_body()
        del unpaid["payment"]
        self.assertEqual(
            self.api.post(self.biz + "orders/prepaid/", unpaid, format="json").status_code, 400
        )
        self.assertEqual(self.place(mode="open").status_code, 400)
        self.assertEqual(self.place(payment={"mode": "bogus"}).status_code, 400)
        self.assertEqual(Order.objects.count(), 2)

    def test_gst_order_totals_equal_invoice(self):
        self.settings_on(kitchen_tokens_enabled=True)
        self.gst_on()
        res = self.place()
        self.assertEqual(res.status_code, 201, res.content)
        inv = self.api.get(self.biz + f"invoices/{res.json()['invoice_id']}/").json()
        self.assertEqual(inv["document_type"], "tax_invoice")
        self.assertEqual(inv["total"], "210.00")
        self.assertEqual(inv["order_id"], res.json()["order_id"])
        self.assertEqual(inv["tokens"][0]["display"], "T-001")
        # a client total that disagrees is refused and nothing is written
        before = Order.objects.count()
        bad = self.place(total="1.00")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(Order.objects.count(), before)

    def test_replay_and_rollback(self):
        self.settings_on(kitchen_tokens_enabled=True)
        body = self.order_body(idempotency_key="same")
        one = self.api.post(self.biz + "orders/prepaid/", body, format="json")
        two = self.api.post(self.biz + "orders/prepaid/", body, format="json")
        self.assertEqual((one.status_code, two.status_code), (201, 200))
        self.assertEqual(one.json(), two.json())
        self.assertEqual(
            (Invoice.objects.count(), Token.objects.count(), Order.objects.count()), (1, 1, 1)
        )

        with mock.patch("orders.prepaid.create_token_for_order", side_effect=RuntimeError("boom")):
            failed = self.place()
        self.assertEqual(failed.status_code, 500)
        self.assertEqual(
            (Invoice.objects.count(), Token.objects.count(), Order.objects.count()), (1, 1, 1)
        )
        self.assertEqual(OrderItem.objects.count(), 1)
        nxt = self.place()
        self.assertEqual(nxt.json()["token_display"], "T-002")
        self.assertTrue(nxt.json()["invoice_number"].endswith("000002"))

    def test_tables(self):
        self.settings_on(kitchen_tokens_enabled=True)
        base = self.biz + "tables/"
        many = self.api.post(base, {"prefix": "Table", "count": 12}, format="json").json()
        self.assertEqual((many["added"], many["skipped"]), (12, 0))
        again = self.api.post(base, {"prefix": "table", "count": 14}, format="json").json()
        self.assertEqual((again["added"], again["skipped"]), (2, 12))
        self.assertEqual(self.api.post(base, {"name": "TABLE 3"}, format="json").status_code, 400)
        self.assertEqual(self.api.post(base, {"name": "Bar 1"}, format="json").json()["added"], 1)
        table = DiningTable.objects.get(name="Table 5")
        renamed = self.api.patch(f"{base}{table.id}/", {"name": "Patio"}, format="json")
        self.assertEqual(renamed.json()["name"], "Patio")
        dup = self.api.patch(f"{base}{table.id}/", {"name": "bar 1"}, format="json")
        self.assertEqual(dup.status_code, 400)
        placed = self.place(order_type="dine_in", table=table.id)
        self.assertEqual((placed.status_code, placed.json()["order_label"]), (201, "Patio"))
        self.assertEqual(self.place(order_type="takeaway", table=table.id).status_code, 400)
        self.api.patch(f"{base}{table.id}/", {"is_active": False}, format="json")
        self.assertEqual(self.place(order_type="dine_in", table=table.id).status_code, 400)
        self.assertEqual(Order.objects.get().label, "Patio")
        self.assertEqual(len(self.api.get(base).json()), 14)
        # Owner-only writes
        manager = self.member("manager", "9100000002")
        self.assertEqual(
            self.client_for(manager).post(base, {"name": "X"}, format="json").status_code, 403
        )
        self.assertEqual(self.client_for(manager).get(base).status_code, 200)

    def test_kitchen_floor_and_staff(self):
        self.settings_on(kitchen_tokens_enabled=True)
        chef = self.member("head_chef", "9100000003", flag=True, name="Chef")
        manager = self.member("manager", "9100000004", name="Manager")
        helper = self.member("helper", "9100000005", flag=False, name="Helper")
        service = self.member("service", "9100000006", name="Server")
        chef_c, mgr_c, helper_c, svc_c = map(self.client_for, (chef, manager, helper, service))

        a = self.place().json()
        b = self.place(payment={"mode": "upi"}).json()
        tok_a, tok_b = a["token_id"], b["token_id"]
        k = self.biz + "kitchen/"

        # Helper without the flag is refused everywhere in the kitchen and on the floor.
        for path in (
            "kitchen/tokens/",
            "kitchen/count/",
            "kitchen/tokens/closed-today/",
            "floor/",
            "floor/count/",
        ):
            self.assertEqual(helper_c.get(self.biz + path).status_code, 403, path)
        self.assertEqual(helper_c.post(f"{k}tokens/{tok_a}/close/").status_code, 403)
        self.assertEqual(
            self.client_for(helper).get(self.biz + f"orders/{a['order_id']}/").status_code, 403
        )

        self.assertEqual(chef_c.get(k + "count/").json(), {"open": 2})
        board = chef_c.get(k + "tokens/?status=open").json()
        self.assertEqual([t["display"] for t in board["tokens"]], ["T-001", "T-002"])
        self.assertEqual((board["amber_minutes"], board["red_minutes"]), (10, 20))
        self.assertEqual(board["tokens"][0]["items"][0]["note"], "no sugar")

        # close twice; Undo as the Head chef within 60 seconds, refused after; Manager any time.
        one = chef_c.post(f"{k}tokens/{tok_a}/close/")
        two = chef_c.post(f"{k}tokens/{tok_a}/close/")
        self.assertEqual(
            (one.json()["already_closed"], two.json()["already_closed"]), (False, True)
        )
        self.assertEqual(two.json()["closed_by_name"], "Chef")
        self.assertEqual(chef_c.post(f"{k}tokens/{tok_a}/reopen/").status_code, 200)
        chef_c.post(f"{k}tokens/{tok_a}/close/")
        Token.objects.filter(id=tok_a).update(closed_at=timezone.now() - timedelta(seconds=90))
        self.assertEqual(chef_c.post(f"{k}tokens/{tok_a}/reopen/").status_code, 403)
        self.assertEqual(mgr_c.post(f"{k}tokens/{tok_a}/reopen/").status_code, 200)
        self.assertEqual(chef_c.get(k + "count/").json(), {"open": 2})

        # closed-today average
        chef_c.post(f"{k}tokens/{tok_a}/close/")
        Token.objects.filter(id=tok_a).update(created_at=timezone.now() - timedelta(minutes=10))
        closed = chef_c.get(k + "tokens/closed-today/").json()
        self.assertEqual(closed["count"], 1)
        self.assertGreaterEqual(closed["average_minutes"], 9.9)

        # floor: Service staff can view and deliver, not bill or place orders.
        f = self.biz + "floor/"
        self.assertEqual(svc_c.get(f + "count/").json(), {"ready": 1, "running": 0})
        groups = {o["id"]: o["group"] for o in svc_c.get(f).json()["orders"]}
        self.assertEqual(groups[a["order_id"]], "ready")
        self.assertEqual(groups[b["order_id"]], "preparing")
        self.assertEqual(svc_c.post(f"{f}tokens/{tok_b}/deliver/").status_code, 400)  # not done yet
        d1 = svc_c.post(f"{f}tokens/{tok_a}/deliver/").json()
        d2 = svc_c.post(f"{f}tokens/{tok_a}/deliver/").json()
        self.assertEqual((d1["already_delivered"], d2["already_delivered"]), (False, True))
        self.assertEqual(svc_c.post(f"{f}tokens/{tok_a}/undeliver/").status_code, 200)
        svc_c.post(f"{f}tokens/{tok_a}/deliver/")
        Token.objects.filter(id=tok_a).update(delivered_at=timezone.now() - timedelta(seconds=90))
        self.assertEqual(svc_c.post(f"{f}tokens/{tok_a}/undeliver/").status_code, 403)
        self.assertEqual(self.api.post(f"{f}tokens/{tok_a}/undeliver/").status_code, 200)
        self.assertEqual(
            svc_c.post(self.biz + "orders/prepaid/", self.order_body(), format="json").status_code,
            403,
        )
        self.assertEqual(
            svc_c.post(self.biz + "invoices/", self.invoice_body(), format="json").status_code, 403
        )
        self.assertEqual(svc_c.get(self.biz + "invoices/").status_code, 403)
        self.assertEqual(svc_c.get(self.biz + "settings/").status_code, 403)
        self.assertEqual(svc_c.get(k + "count/").status_code, 403)  # no kitchen flag
        # reopening a delivered token clears delivered
        svc_c.post(f"{f}tokens/{tok_a}/deliver/")
        self.assertEqual(mgr_c.post(f"{k}tokens/{tok_a}/reopen/").status_code, 200)
        reopened = Token.objects.get(id=tok_a)
        self.assertEqual((reopened.status, reopened.delivered_at), ("open", None))

        # order read endpoint permissions
        detail = self.biz + f"orders/{a['order_id']}/"
        for client, code in (
            (self.api, 200),
            (mgr_c, 200),
            (chef_c, 200),
            (svc_c, 200),
            (helper_c, 403),
        ):
            self.assertEqual(client.get(detail).status_code, code)
        self.assertEqual(self.api.get(self.biz + "orders/999999/").status_code, 404)

    def test_open_tokens_filter_and_void(self):
        self.settings_on(kitchen_tokens_enabled=True)
        a = self.place().json()
        plain = self.api.post(self.biz + "invoices/", self.invoice_body(), format="json").json()
        listed = self.api.get(self.biz + "invoices/?open_tokens=1").json()["results"]
        self.assertEqual([r["id"] for r in listed], [a["invoice_id"]])
        self.assertIsNone(
            next(
                r
                for r in self.api.get(self.biz + "invoices/").json()["results"]
                if r["id"] == plain["id"]
            )["order_id"]
        )
        # voiding leaves the order and its tokens untouched
        void = self.api.post(self.biz + f"invoices/{a['invoice_id']}/void/", {}, format="json")
        self.assertEqual(void.json()["status"], "void")
        order = Order.objects.get(id=a["order_id"])
        self.assertEqual((order.status, order.invoice_id), ("closed", a["invoice_id"]))
        self.assertEqual(order.tokens.get().status, "open")
        # sales by invoice: the voided one is gone, the plain one stays; payload has token fields
        today = timezone.localdate().isoformat()
        day = self.api.get(self.biz + f"sales/day/?date={today}").json()
        self.assertEqual([o["id"] for o in day["orders"]], [plain["id"]])

    def test_sales_by_invoice_carries_tokens(self):
        self.settings_on(kitchen_tokens_enabled=True)
        a = self.place().json()
        today = timezone.localdate().isoformat()
        day = self.api.get(self.biz + f"sales/day/?date={today}").json()
        row = day["orders"][0]
        self.assertEqual(row["id"], a["invoice_id"])
        self.assertEqual(row["order_label"], "Counter")
        self.assertEqual(row["tokens"][0]["display"], "T-001")
        self.assertFalse(row["tokens"][0]["delivered"])

    def test_admin_delete_business_still_works(self):
        self.settings_on(kitchen_tokens_enabled=True)
        self.api.post(self.biz + "tables/", {"name": "Bar 1"}, format="json")
        table = DiningTable.objects.get()
        self.place(order_type="dine_in", table=table.id)
        self.assertEqual(Token.objects.count(), 1)
        delete_business_and_its_data(self.business)
        self.assertFalse(Business.objects.filter(id=self.bid).exists())
        self.assertEqual(
            (Order.objects.count(), Token.objects.count(), DiningTable.objects.count()), (0, 0, 0)
        )
