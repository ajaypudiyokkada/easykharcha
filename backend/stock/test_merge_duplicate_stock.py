"""merge_duplicate_stock: dry run by default, demo business only, moves rows then turns off."""

from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from accounts.models import User
from businesses.creation import create_business
from stock.management.commands import merge_duplicate_stock as cmd
from stock.models import SellItem, SellItemIngredient, StockItem, Unit


class MergeDuplicateStockTests(TestCase):
    def setUp(self):
        owner = User.objects.create_user(mobile="9100004200", name="O", password="x-Pass-1")
        self.owner = owner
        self.business = create_business(user=owner, name="Demo", business_type="cafe")
        self._patch = cmd.DEMO_BUSINESS_ID
        cmd.DEMO_BUSINESS_ID = self.business.id
        self.addCleanup(setattr, cmd, "DEMO_BUSINESS_ID", self._patch)

        def item(name):
            return StockItem.objects.create(
                business=self.business,
                name=name,
                unit=Unit.G,
                unit_family="weight",
                created_by=owner,
            )

        self.plain = item("Onion")
        self.noted = item("Onion, sliced")
        self.other = item("Salt")
        self.dish = SellItem.objects.create(
            business=self.business, name="Fries", selling_price="50", created_by=owner
        )
        self.other_dish = SellItem.objects.create(
            business=self.business, name="Soup", selling_price="50", created_by=owner
        )
        SellItemIngredient.objects.create(sell_item=self.dish, stock_item=self.plain, quantity=10)
        SellItemIngredient.objects.create(sell_item=self.dish, stock_item=self.noted, quantity=5)
        SellItemIngredient.objects.create(
            sell_item=self.other_dish, stock_item=self.noted, quantity=7
        )

    def run_cmd(self, *args):
        out = StringIO()
        call_command("merge_duplicate_stock", *args, stdout=out)
        return out.getvalue()

    def test_dry_run_changes_nothing(self):
        text = self.run_cmd()
        self.assertIn("DRY RUN", text)
        self.assertIn("MERGE", text)
        self.assertEqual(StockItem.objects.filter(active=True, business=self.business).count(), 3)
        self.assertEqual(SellItemIngredient.objects.count(), 3)

    def test_apply_moves_lines_sums_clashes_and_turns_off_the_duplicate(self):
        self.run_cmd("--apply")
        active = list(StockItem.objects.filter(business=self.business, active=True).order_by("id"))
        onions = [i for i in active if i.name == "Onion"]
        self.assertEqual(len(onions), 1)  # the most-used one stays, renamed to the plain name
        keeper = onions[0]
        self.assertEqual(StockItem.objects.filter(business=self.business, active=False).count(), 1)
        self.assertEqual(self.dish.ingredients.get().quantity, 15)
        self.assertEqual(self.dish.ingredients.get().stock_item_id, keeper.id)
        self.assertEqual(self.other_dish.ingredients.get().stock_item_id, keeper.id)
        self.assertTrue(StockItem.objects.get(id=self.other.id).active)

    def test_apply_leaves_another_business_untouched(self):
        other = create_business(
            user=User.objects.create_user(mobile="9100004201", name="P", password="x-Pass-1"),
            name="Other",
            business_type="cafe",
        )
        pair = [
            StockItem.objects.create(
                business=other,
                name=name,
                unit=Unit.G,
                unit_family="weight",
                created_by=self.owner,
            )
            for name in ("Onion", "Onion, sliced")
        ]
        theirs = SellItem.objects.create(
            business=other, name="Soup", selling_price="50", created_by=self.owner
        )
        SellItemIngredient.objects.create(sell_item=theirs, stock_item=pair[0], quantity=3)
        SellItemIngredient.objects.create(sell_item=theirs, stock_item=pair[1], quantity=4)
        self.run_cmd("--apply")
        for item in pair:
            item.refresh_from_db()
            self.assertTrue(item.active)
        self.assertEqual([i.name for i in pair], ["Onion", "Onion, sliced"])
        self.assertEqual(
            sorted(theirs.ingredients.values_list("stock_item_id", "quantity")),
            sorted([(pair[0].id, 3), (pair[1].id, 4)]),
        )

    def test_refuses_any_other_business(self):
        with self.assertRaises(CommandError):
            call_command("merge_duplicate_stock", "--business", str(self.business.id + 1))
