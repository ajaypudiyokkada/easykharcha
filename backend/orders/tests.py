"""Step 1 (Orders add-on) light tests. Run with: python manage.py test orders"""

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import transaction
from django.test import TestCase

from accounts.models import User
from businesses.business_settings import BusinessSettingsSerializer
from businesses.creation import create_business
from invoices.models import Invoice
from invoices.service import create_invoice_from_lines
from sales.models import Sale
from sales.service import business_today
from stock.models import SellItem

from .models import format_token
from .service import next_token_number

IST = ZoneInfo("Asia/Kolkata")


class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(mobile="9876500001", name="Owner", password="x-Pass-1")
        self.business = create_business(user=self.user, name="Test Cafe")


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
