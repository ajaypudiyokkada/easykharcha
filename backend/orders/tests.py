"""Step 1 (Orders add-on) light tests. Run with: python manage.py test orders"""

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import transaction
from django.test import TestCase

from accounts.models import User
from businesses.business_settings import BusinessSettingsSerializer
from businesses.creation import create_business
from businesses.models import Business
from invoices.models import Invoice
from invoices.service import create_invoice_from_lines
from sales.models import Sale
from sales.service import business_today
from stock.models import SellItem

from .models import DiningTable, Order, OrderItem, Token, format_token
from .service import next_token_number

IST = ZoneInfo("Asia/Kolkata")


class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(mobile="9876500001", name="Owner", password="x-Pass-1")
        self.business = create_business(user=self.user, name="Test Cafe")
        Business.objects.filter(pk=self.business.pk).update(
            plan="pro"
        )  # Pricing step 1: Kitchen needs a plan
        self.business.refresh_from_db()


class TokenNumberingTests(_Base):
    def test_restarts_on_a_new_business_day_and_never_duplicates(self):
        # day_starts_hour defaults to 5: 01:00 on the 11th still belongs to the 10th.
        late = datetime(2026, 6, 10, 23, 0, tzinfo=IST)
        after_midnight = datetime(2026, 6, 11, 1, 0, tzinfo=IST)
        next_morning = datetime(2026, 6, 11, 6, 0, tzinfo=IST)

        (day_a, n1), (day_b, n2) = (
            next_token_number(self.business, late),
            next_token_number(self.business, after_midnight),
        )
        self.assertEqual((n1, n2), (1, 2))
        self.assertEqual(day_a, day_b)
        self.assertEqual(day_a.isoformat(), "2026-06-10")

        day_c, n3 = next_token_number(self.business, next_morning)
        self.assertEqual((day_c.isoformat(), n3), ("2026-06-11", 1))

        numbers = [next_token_number(self.business, next_morning)[1] for _ in range(20)]
        self.assertEqual(numbers, list(range(2, 22)))

    def test_display_format(self):
        self.assertEqual(format_token(42), "T-042")
        self.assertEqual(format_token(1000), "T-1000")


class InvoiceCoreInsideOuterAtomicTests(_Base):
    def _lines(self):
        item = SellItem.objects.create(
            business=self.business, name="Tea", selling_price=Decimal("20"), created_by=self.user
        )
        return [
            {
                "sell_item": item,
                "quantity": Decimal("2"),
                "rate": Decimal("20"),
                "amount": Decimal("40.00"),
            }
        ]

    def _create(self, lines, key):
        return create_invoice_from_lines(
            business=self.business,
            user=self.user,
            lines=lines,
            sale_date=business_today(self.business),
            idempotency_key=key,
        )

    def test_commits_with_the_outer_block(self):
        lines = self._lines()
        with transaction.atomic():
            invoice, created = self._create(lines, "k1")
        self.assertTrue(created)
        self.assertEqual(invoice.total, Decimal("40.00"))
        self.assertEqual(Sale.objects.filter(business=self.business).count(), 1)

    def test_rolls_back_with_the_outer_block(self):
        lines = self._lines()
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                self._create(lines, "k2")
                raise RuntimeError("the order failed after the invoice")
        self.assertEqual(Invoice.objects.filter(business=self.business).count(), 0)
        self.assertEqual(Sale.objects.filter(business=self.business).count(), 0)


class SettingsTests(_Base):
    def test_defaults(self):
        s = self.business.settings
        self.assertFalse(s.kitchen_tokens_enabled)
        self.assertFalse(s.open_orders_enabled)
        self.assertEqual(s.default_order_mode, "prepaid")
        self.assertTrue(s.show_token_on_bill)
        self.assertEqual((s.wait_amber_minutes, s.wait_red_minutes), (10, 20))

    def test_red_must_come_after_amber(self):
        s = self.business.settings
        bad = BusinessSettingsSerializer(
            s, data={"wait_amber_minutes": 15, "wait_red_minutes": 15}, partial=True
        )
        self.assertFalse(bad.is_valid())
        self.assertIn("wait_red_minutes", bad.errors)
        only_amber = BusinessSettingsSerializer(s, data={"wait_amber_minutes": 25}, partial=True)
        self.assertFalse(only_amber.is_valid())
        ok = BusinessSettingsSerializer(
            s, data={"wait_amber_minutes": 5, "wait_red_minutes": 30}, partial=True
        )
        self.assertTrue(ok.is_valid(), ok.errors)


class PrepaidFlowTests(_Base):
    """Step 2: POST orders/prepaid/ and the kitchen close endpoint."""

    def setUp(self):
        super().setUp()
        from rest_framework.test import APIClient

        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.item = SellItem.objects.create(
            business=self.business, name="Tea", selling_price=Decimal("20"), created_by=self.user
        )
        self.url = f"/api/v1/businesses/{self.business.id}/orders/prepaid/"

    def _body(self, **extra):
        body = {
            "label": "Counter",
            "order_type": "takeaway",
            "items": [{"sell_item": self.item.id, "quantity": "2", "note": "less sugar"}],
            "payment": {"mode": "cash"},
            "idempotency_key": "order-key-1",
        }
        body.update(extra)
        return body

    def _enable(self):
        settings_row = self.business.settings
        settings_row.kitchen_tokens_enabled = True
        settings_row.save(update_fields=["kitchen_tokens_enabled"])

    def test_happy_path_and_replay(self):
        off = self.client.post(self.url, self._body(), format="json")
        self.assertEqual(off.status_code, 403)
        self.assertEqual(
            off.json()["error"]["message"], "Kitchen tokens are off for this business."
        )

        self._enable()
        first = self.client.post(self.url, self._body(), format="json")
        self.assertEqual(first.status_code, 201, first.content)
        data = first.json()
        self.assertEqual(data["token_display"], "T-001")
        order = Order.objects.get(id=data["order_id"])
        self.assertEqual(order.status, "closed")
        self.assertEqual(order.invoice_id, data["invoice_id"])
        self.assertEqual(order.items.get().note, "less sugar")
        self.assertEqual(order.tokens.get().items.count(), 1)
        self.assertEqual(order.invoice.payment_status, "paid")

        again = self.client.post(self.url, self._body(), format="json")
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json(), data)
        self.assertEqual(Invoice.objects.count(), 1)
        self.assertEqual(Token.objects.count(), 1)

        listing = self.client.get(f"/api/v1/businesses/{self.business.id}/invoices/?open_tokens=1")
        row = listing.json()["results"][0]
        self.assertEqual(row["order_label"], "Counter")
        self.assertEqual(row["tokens"][0]["display"], "T-001")

    def test_token_failure_rolls_back_invoice_and_order(self):
        from unittest import mock

        self._enable()
        with mock.patch("orders.prepaid.create_token_for_order", side_effect=RuntimeError("boom")):
            failed = self.client.post(self.url, self._body(), format="json")
        self.assertEqual(failed.status_code, 500)
        self.assertEqual(failed.json()["error"]["code"], "server_error")
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderItem.objects.count(), 0)
        self.assertEqual(Invoice.objects.count(), 0)
        self.assertEqual(Sale.objects.count(), 0)
        # the next real order still gets invoice number 1 and token T-001: nothing was burnt
        ok = self.client.post(self.url, self._body(idempotency_key="k-2"), format="json")
        self.assertEqual(ok.status_code, 201, ok.content)
        self.assertEqual(ok.json()["token_display"], "T-001")
        self.assertTrue(ok.json()["invoice_number"].endswith("000001"))

    def test_unpaid_and_open_are_refused(self):
        self._enable()
        no_payment = self._body()
        del no_payment["payment"]
        res = self.client.post(self.url, no_payment, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("must be paid", res.json()["error"]["message"])
        opened = self.client.post(self.url, self._body(mode="open"), format="json")
        self.assertEqual(opened.status_code, 400)
        self.assertEqual(opened.json()["error"]["message"], "Open orders are not available yet.")
        self.assertEqual(Order.objects.count(), 0)

    def test_close_is_safe_twice(self):
        self._enable()
        self.client.post(self.url, self._body(), format="json")
        token = Token.objects.get()
        close = f"/api/v1/businesses/{self.business.id}/kitchen/tokens/{token.id}/close/"
        one = self.client.post(close)
        self.assertEqual((one.status_code, one.json()["already_closed"]), (200, False))
        two = self.client.post(close)
        self.assertEqual((two.status_code, two.json()["already_closed"]), (200, True))
        self.assertEqual(two.json()["closed_by_name"], "Owner")
        count = self.client.get(f"/api/v1/businesses/{self.business.id}/kitchen/count/")
        self.assertEqual(count.json(), {"open": 0})

    def test_closer_can_undo_for_a_minute_others_cannot(self):
        from datetime import timedelta

        from django.utils import timezone
        from rest_framework.test import APIClient

        from businesses.models import Access

        self._enable()
        self.client.post(self.url, self._body(), format="json")
        token = Token.objects.get()
        chef = User.objects.create_user(mobile="9876500002", name="Chef", password="1234")
        Access.objects.create(
            user=chef, business=self.business, role="head_chef", can_use_kitchen=True
        )
        other = User.objects.create_user(mobile="9876500003", name="Other", password="1234")
        Access.objects.create(
            user=other, business=self.business, role="helper", can_use_kitchen=True
        )
        base = f"/api/v1/businesses/{self.business.id}/kitchen/tokens/{token.id}/"

        chef_client = APIClient()
        chef_client.force_authenticate(chef)
        other_client = APIClient()
        other_client.force_authenticate(other)

        self.assertEqual(chef_client.post(base + "close/").status_code, 200)
        self.assertEqual(other_client.post(base + "reopen/").status_code, 403)
        self.assertEqual(chef_client.post(base + "reopen/").status_code, 200)

        chef_client.post(base + "close/")
        Token.objects.filter(id=token.id).update(closed_at=timezone.now() - timedelta(seconds=90))
        self.assertEqual(chef_client.post(base + "reopen/").status_code, 403)
        self.assertEqual(self.client.post(base + "reopen/").status_code, 200)  # the Owner, any time

    def test_generate_unique_names_and_order_with_a_table(self):
        self._enable()
        base = f"/api/v1/businesses/{self.business.id}/tables/"
        one = self.client.post(base, {"name": "Bar 1"}, format="json")
        self.assertEqual((one.status_code, one.json()["added"]), (201, 1))
        clash = self.client.post(base, {"name": "bar 1"}, format="json")
        self.assertEqual(clash.status_code, 400)

        many = self.client.post(base, {"prefix": "Table", "count": 12}, format="json")
        self.assertEqual((many.json()["added"], many.json()["skipped"]), (12, 0))
        again = self.client.post(base, {"prefix": "table", "count": 14}, format="json")
        self.assertEqual((again.json()["added"], again.json()["skipped"]), (2, 12))
        listing = self.client.get(base).json()
        self.assertEqual(len(listing), 15)
        self.assertEqual(listing[0]["name"], "Bar 1")

        table = DiningTable.objects.get(name="Table 4")
        placed = self.client.post(
            self.url,
            self._body(order_type="dine_in", table=table.id, label="ignored"),
            format="json",
        )
        self.assertEqual(placed.status_code, 201, placed.content)
        self.assertEqual(placed.json()["order_label"], "Table 4")
        self.assertEqual(Order.objects.get().table_id, table.id)

        wrong = self.client.post(
            self.url, self._body(table=table.id, idempotency_key="k9"), format="json"
        )  # takeaway with a table
        self.assertEqual(wrong.status_code, 400)

        gone = self.client.patch(f"{base}{table.id}/", {"is_active": False}, format="json")
        self.assertFalse(gone.json()["is_active"])
        self.assertEqual(len(self.client.get(base).json()), 14)
        self.assertEqual(Order.objects.get().label, "Table 4")  # history keeps its label

    def test_deliver_flow_and_service_staff(self):
        from datetime import timedelta

        from django.utils import timezone
        from rest_framework.test import APIClient

        from businesses.models import Access

        self._enable()
        self.client.post(self.url, self._body(), format="json")
        token = Token.objects.get()
        biz = f"/api/v1/businesses/{self.business.id}/"
        base = f"{biz}floor/tokens/{token.id}/"

        service = User.objects.create_user(mobile="9876500004", name="Server", password="1234")
        Access.objects.create(user=service, business=self.business, role="service")
        helper = User.objects.create_user(mobile="9876500005", name="Helper", password="1234")
        Access.objects.create(user=helper, business=self.business, role="helper")
        server_client = APIClient()
        server_client.force_authenticate(service)
        helper_client = APIClient()
        helper_client.force_authenticate(helper)

        # Not Done yet: cannot be delivered.
        early = server_client.post(base + "deliver/")
        self.assertEqual(early.status_code, 400)
        self.assertEqual(server_client.get(biz + "floor/count/").json(), {"ready": 0, "running": 0})
        floor = server_client.get(biz + "floor/").json()["orders"]
        self.assertEqual([o["group"] for o in floor], ["preparing"])

        self.client.post(f"{biz}kitchen/tokens/{token.id}/close/")
        self.assertEqual(server_client.get(biz + "floor/count/").json(), {"ready": 1, "running": 0})
        one = server_client.post(base + "deliver/")
        self.assertEqual((one.status_code, one.json()["already_delivered"]), (200, False))
        two = server_client.post(base + "deliver/")
        self.assertEqual((two.status_code, two.json()["already_delivered"]), (200, True))
        self.assertEqual(two.json()["delivered_by_name"], "Server")
        floor = server_client.get(biz + "floor/").json()["orders"]
        self.assertEqual([o["group"] for o in floor], ["delivered"])

        # Undo: the deliverer within the minute, not after it; the Owner any time.
        self.assertEqual(server_client.post(base + "undeliver/").status_code, 200)
        server_client.post(base + "deliver/")
        Token.objects.filter(id=token.id).update(
            delivered_at=timezone.now() - timedelta(seconds=90)
        )
        self.assertEqual(server_client.post(base + "undeliver/").status_code, 403)
        self.assertEqual(self.client.post(base + "undeliver/").status_code, 200)

        # Service staff can deliver but cannot bill or place orders; a Helper cannot see the Floor.
        self.assertEqual(server_client.post(self.url, self._body(), format="json").status_code, 403)
        self.assertEqual(
            server_client.post(
                f"{biz}invoices/",
                {"sale_date": "2026-01-01", "lines": []},
                format="json",
            ).status_code,
            403,
        )
        self.assertEqual(helper_client.get(biz + "floor/").status_code, 403)
        self.assertEqual(helper_client.get(biz + "floor/count/").status_code, 403)
        self.assertEqual(helper_client.post(base + "deliver/").status_code, 403)

    def test_order_detail_endpoint(self):
        self._enable()
        placed = self.client.post(self.url, self._body(), format="json").json()
        base = f"/api/v1/businesses/{self.business.id}/orders/{placed['order_id']}/"
        res = self.client.get(base)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["invoice_number"], placed["invoice_number"])
        token = data["tokens"][0]
        self.assertEqual((token["display"], token["status"]), ("T-001", "open"))
        self.assertEqual(token["items"][0]["note"], "less sugar")
        settings_row = self.business.settings
        settings_row.kitchen_tokens_enabled = False
        settings_row.save(update_fields=["kitchen_tokens_enabled"])
        self.assertEqual(self.client.get(base).status_code, 403)
