"""Small fractions of a pack or piece never show as 0."""

from decimal import Decimal

from django.test import SimpleTestCase

from .units import display_quantity


class SmallQuantityDisplayTests(SimpleTestCase):
    def show(self, qty, unit):
        value, shown = display_quantity(Decimal(qty), unit)
        return format(value, "f"), shown

    def test_a_small_pack_fraction_keeps_three_decimals(self):
        self.assertEqual(self.show("0.005", "pack"), ("0.005", "pack"))
        self.assertEqual(self.show("0.125", "packet"), ("0.125", "packet"))
        self.assertEqual(self.show("0.5", "piece"), ("0.5", "piece"))

    def test_a_non_zero_amount_is_never_shown_as_zero(self):
        self.assertEqual(self.show("0.0004", "pack"), ("0.001", "pack"))
        self.assertEqual(self.show("0.004", "kg")[0], "0.004")

    def test_whole_numbers_and_zero_are_unchanged(self):
        self.assertEqual(self.show("3", "pack"), ("3", "pack"))
        self.assertEqual(self.show("0", "pack"), ("0", "pack"))
        self.assertEqual(self.show("12.50", "piece"), ("12.5", "piece"))

    def test_weight_and_volume_still_show_two_decimals(self):
        self.assertEqual(self.show("1234", "g"), ("1.23", "kg"))
        self.assertEqual(self.show("250", "ml"), ("250", "ml"))
