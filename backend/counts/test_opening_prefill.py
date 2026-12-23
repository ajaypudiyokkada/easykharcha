"""An opening count starts from the last closing count, minus wastage and plus purchases since."""

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from businesses.models import Access, AccessRole
from counts.models import CountLine, CountLineState, CountType, StockCount
from purchases.models import Purchase, PurchaseLine
from stock.models import StockItem, Unit
from wastage.models import WastageEntry, WastageReason


class OpeningPrefillTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            mobile="9100009100", name="Jahidul", password="x-Pass-1"
        )
        self.business = create_business(user=self.owner, name="Wings", business_type="restaurant")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}"

        def item(name, unit=Unit.G, family="weight"):
            return StockItem.objects.create(
                business=self.business,
                name=name,
                unit=unit,
                unit_family=family,
                created_by=self.owner,
            )

        self.flour = item("Flour")
        self.milk = item("Milk", Unit.ML, "volume")
        self.eggs = item("Eggs", Unit.PIECE, "count")
        self.salt = item("Salt")
        self.closing_at = timezone.now() - timedelta(hours=3)

    # --- helpers --------------------------------------------------------------------------------

    def closing(self, quantities: dict, skipped=()):
        count = StockCount.objects.create(
            business=self.business,
            count_type=CountType.CLOSING,
            business_date=timezone.localdate() - timedelta(days=1),
            counted_by=self.owner,
            deadline_at=self.closing_at,
        )
        StockCount.objects.filter(id=count.id).update(submitted_at=self.closing_at)
        for stock_item, qty in quantities.items():
            CountLine.objects.create(
                count=count,
                stock_item=stock_item,
                counted_qty=Decimal(qty),
                state=CountLineState.COUNTED,
            )
        for stock_item in skipped:
            CountLine.objects.create(
                count=count, stock_item=stock_item, state=CountLineState.SKIPPED
            )
        return count

    def waste(self, stock_item, qty, before=False):
        entry = WastageEntry.objects.create(
            business=self.business,
            stock_item=stock_item,
            quantity=Decimal(qty),
            reason=WastageReason.values[0],
            recorded_by=self.owner,
        )
        if before:
            WastageEntry.objects.filter(id=entry.id).update(
                recorded_at=self.closing_at - timedelta(hours=1)
            )

    def buy(self, stock_item, qty, before=False):
        purchase = Purchase.objects.create(
            business=self.business,
            purchase_date_time=timezone.now(),
            total_amount=Decimal("10"),
            recorded_by=self.owner,
        )
        PurchaseLine.objects.create(
            purchase=purchase,
            stock_item=stock_item,
            quantity=Decimal(qty),
            unit_price=Decimal("1"),
            line_total=Decimal("10"),
        )
        if before:
            Purchase.objects.filter(id=purchase.id).update(
                created_at=self.closing_at - timedelta(hours=1),
                purchase_date_time=self.closing_at - timedelta(hours=1),
            )

    def form(self, kind="opening", api=None):
        response = (api or self.api).get(f"{self.base}/counts/form/?type={kind}")
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        return body, {i["name"]: i for i in body["items"]}

    # --- the form -------------------------------------------------------------------------------

    def test_opening_starts_from_closing_minus_wastage_plus_purchases(self):
        self.closing({self.flour: "10000", self.milk: "4000"})
        self.waste(self.flour, "2000")
        self.buy(self.flour, "5000")
        self.waste(self.milk, "500", before=True)  # before the closing: already in its count
        self.buy(self.milk, "9000", before=True)
        body, items = self.form()
        self.assertEqual(items["Flour"]["prefill_qty"], "13000")
        self.assertEqual(items["Flour"]["prefill_wastage"], "2000")
        self.assertEqual(items["Flour"]["prefill_bought"], "5000")
        self.assertEqual(items["Milk"]["prefill_qty"], "4000")
        self.assertIsNone(items["Milk"]["prefill_wastage"])
        self.assertIsNone(items["Milk"]["prefill_bought"])
        self.assertEqual(body["prefill"]["latest_count_id"], StockCount.objects.get().id)

    def test_an_item_not_counted_at_closing_starts_from_zero_plus_later_purchases(self):
        self.closing({self.flour: "100"}, skipped=[self.salt])
        self.buy(self.salt, "750")
        self.waste(self.eggs, "3")  # never counted, only wastage: still never below 0
        _, items = self.form()
        self.assertEqual(items["Salt"]["prefill_qty"], "750")
        self.assertEqual(items["Eggs"]["prefill_qty"], "0")

    def test_wastage_larger_than_the_closing_count_never_goes_below_zero(self):
        self.closing({self.flour: "500"})
        self.waste(self.flour, "800")
        _, items = self.form()
        self.assertEqual(items["Flour"]["prefill_qty"], "0")

    def test_deleted_wastage_and_purchases_are_ignored(self):
        self.closing({self.flour: "1000"})
        self.waste(self.flour, "300")
        WastageEntry.objects.update(is_deleted=True)
        self.buy(self.flour, "200")
        Purchase.objects.update(is_deleted=True)
        _, items = self.form()
        self.assertEqual(items["Flour"]["prefill_qty"], "1000")

    def test_no_previous_closing_count_means_no_prefill(self):
        body, items = self.form()
        self.assertIsNone(body["prefill"])
        self.assertNotIn("prefill_qty", items["Flour"])

    def test_the_closing_count_form_is_never_prefilled(self):
        self.closing({self.flour: "1000"})
        body, items = self.form("closing")
        self.assertIsNone(body["prefill"])
        self.assertNotIn("prefill_qty", items["Flour"])

    def test_a_staff_count_stays_blind(self):
        self.closing({self.flour: "1000"})
        helper = User.objects.create_user(mobile="9100009101", name="H", password="x-Pass-1")
        Access.objects.create(user=helper, business=self.business, role=AccessRole.HELPER)
        staff = APIClient()
        staff.force_authenticate(helper)
        body, items = self.form(api=staff)
        self.assertIsNone(body["prefill"])
        self.assertNotIn("prefill_qty", items["Flour"])

    # --- saving ---------------------------------------------------------------------------------

    def save(self, quantities: dict, key="open-1"):
        lines = [
            {"stock_item": i.id, "state": "counted", "counted_qty": q, "entry_unit": None}
            if q is not None
            else {"stock_item": i.id, "state": "skipped", "counted_qty": None}
            for i, q in quantities.items()
        ]
        return self.api.post(
            f"{self.base}/counts/",
            {"type": "opening", "idempotency_key": key, "lines": lines},
            format="json",
        )

    def test_untouched_and_edited_lines_are_both_saved_as_counted(self):
        self.closing({self.flour: "10000", self.milk: "4000", self.eggs: "30", self.salt: "50"})
        self.buy(self.flour, "5000")
        # Flour untouched (15000), Milk edited (3500); Eggs and Salt left at their closing values.
        response = self.save(
            {self.flour: "15000", self.milk: "3500", self.eggs: "30", self.salt: "50"}
        )
        self.assertEqual(response.status_code, 201, response.content)
        count = StockCount.objects.get(id=response.json()["id"])
        saved = {line.stock_item.name: line for line in count.lines.all()}
        for line in saved.values():
            self.assertEqual(line.state, CountLineState.COUNTED)
        self.assertEqual(saved["Flour"].counted_qty, Decimal("15000"))
        self.assertEqual(saved["Milk"].counted_qty, Decimal("3500"))

    def test_an_untouched_prefilled_value_never_asks_for_confirmation(self):
        # 400 kg counted + 200 kg bought = 600 kg: over the 500 kg limit that makes a typed value ask.
        self.closing({self.flour: "400000", self.milk: "100", self.eggs: "1", self.salt: "1"})
        self.buy(self.flour, "200000")
        response = self.save(
            {self.flour: "600000", self.milk: "100", self.eggs: "1", self.salt: "1"}
        )
        self.assertEqual(response.status_code, 201, response.content)
        count = StockCount.objects.get(id=response.json()["id"])
        self.assertFalse(count.lines.filter(confirmed_unusual=True).exists())

    def test_the_same_value_typed_without_a_prefill_does_ask(self):
        # No closing count to start from: 600 kg is just a big number.
        response = self.save(
            {self.flour: "600000", self.milk: "100", self.eggs: "1", self.salt: "1"}
        )
        self.assertEqual(response.status_code, 409, response.content)

    def test_a_typed_value_far_above_the_prefill_still_asks(self):
        self.closing({self.flour: "100", self.milk: "100", self.eggs: "1", self.salt: "1"})
        response = self.save(
            {self.flour: "9000000", self.milk: "100", self.eggs: "1", self.salt: "1"}
        )
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()["error"]["code"], "needs_confirmation")


class PerItemLastCountTests(OpeningPrefillTests):
    """Each item starts from its OWN most recent count, whichever count that was."""

    def count(self, kind, hours_ago, quantities, source="manual"):
        count = StockCount.objects.create(
            business=self.business,
            count_type=kind,
            business_date=timezone.localdate() - timedelta(days=1),
            counted_by=self.owner,
            deadline_at=timezone.now(),
            source=source,
        )
        StockCount.objects.filter(id=count.id).update(
            submitted_at=timezone.now() - timedelta(hours=hours_ago)
        )
        for stock_item, qty in quantities.items():
            CountLine.objects.create(
                count=count,
                stock_item=stock_item,
                counted_qty=Decimal(qty),
                state=CountLineState.COUNTED,
            )
        return count

    def buy_at(self, stock_item, qty, hours_ago):
        purchase = Purchase.objects.create(
            business=self.business,
            purchase_date_time=timezone.now() - timedelta(hours=hours_ago),
            total_amount=Decimal("10"),
            recorded_by=self.owner,
        )
        PurchaseLine.objects.create(
            purchase=purchase,
            stock_item=stock_item,
            quantity=Decimal(qty),
            unit_price=Decimal("1"),
            line_total=Decimal("10"),
        )

    def test_an_item_missing_from_the_later_closing_starts_from_its_earlier_count_plus_purchases(
        self,
    ):
        # Counted 84 in an import at 8:29 pm; the 10:40 pm closing did not count it; 80 bought since.
        self.count(CountType.OPENING, 20, {self.milk: "84"}, source="imported")
        self.count(CountType.CLOSING, 10, {self.flour: "5000"})
        self.buy_at(self.milk, "80", 2)
        _, items = self.form()
        self.assertEqual(items["Milk"]["prefill_qty"], "164")
        self.assertEqual(items["Milk"]["prefill_bought"], "80")
        self.assertEqual(items["Flour"]["prefill_qty"], "5000")

    def test_purchases_and_wastage_are_cut_at_each_items_own_last_count(self):
        self.count(CountType.OPENING, 30, {self.flour: "100", self.milk: "100"})
        self.count(CountType.CLOSING, 10, {self.flour: "200"})
        self.buy_at(self.flour, "50", 20)  # before flour's last count: already in it
        self.buy_at(self.milk, "50", 20)  # after milk's last count: added
        self.waste(self.milk, "30")
        _, items = self.form()
        self.assertEqual(items["Flour"]["prefill_qty"], "200")
        self.assertEqual(items["Milk"]["prefill_qty"], "120")  # 100 + 50 - 30

    def test_only_an_item_never_counted_starts_from_zero(self):
        self.count(CountType.CLOSING, 10, {self.flour: "100"})
        _, items = self.form()
        self.assertEqual(items["Salt"]["prefill_qty"], "0")
        self.assertEqual(items["Flour"]["prefill_qty"], "100")

    def test_nothing_counted_ever_means_no_prefill(self):
        body, items = self.form()
        self.assertIsNone(body["prefill"])
        self.assertNotIn("prefill_qty", items["Flour"])
