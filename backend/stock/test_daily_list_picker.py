"""The daily count list picker, the shelf guesses and the "owner edited it" rule.
Run with: python manage.py test stock.test_daily_list_picker"""

from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from counts.models import CountLine, CountLineState, CountType, StockCount
from sales.models import Sale, SaleSource
from stock.count_lists import pick_daily_items, suggest_daily_items
from stock.models import CountFrequency, SellItem, SellItemIngredient, StockItem
from stock.storage_areas import assign_missing_areas, guess_area_name, reguess_areas


def assign_daily_items(business):
    """What an owner does in the picker: take EK's suggestion and save it."""
    ids = suggest_daily_items(business)
    StockItem.objects.filter(business=business, active=True).update(
        count_frequency=CountFrequency.WEEKLY
    )
    StockItem.objects.filter(id__in=ids).update(count_frequency=CountFrequency.DAILY)
    return len(ids)


class DailyListPickerTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = User.objects.create_user(mobile="9100009800", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Cafe", business_type="cafe")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"
        self.items = {}

    def stock(self, name, *, price=None, unit="g", family="weight", **extra):
        item = StockItem.objects.create(
            business=self.business,
            name=name,
            unit=unit,
            unit_family=family,
            created_by=self.owner,
            usual_price=Decimal(price) if price is not None else None,
            **extra,
        )
        self.items[name] = item
        return item

    def counted(self, name, qty):
        count, _ = StockCount.objects.get_or_create(
            business=self.business,
            count_type=CountType.CLOSING,
            business_date=timezone.localdate() - timedelta(days=9),
            defaults={"counted_by": self.owner, "deadline_at": timezone.now()},
        )
        CountLine.objects.create(
            count=count,
            stock_item=self.items[name],
            counted_qty=Decimal(qty),
            state=CountLineState.COUNTED,
        )

    def seed_cafe(self):
        """Chicken, wings, buns, bread and cans (boosted, little history), cheap fillers worth more
        than the syrups, two syrups and a spice."""
        for name in ("Chicken", "Chicken wings", "Burger buns", "Bread", "Coke can"):
            unit, family = ("can", "count") if "can" in name else ("g", "weight")
            self.stock(name, price="2", unit=unit, family=family)
        for n in range(9):
            self.stock(f"Filler {n}", price=str(10 + n))
            self.counted(f"Filler {n}", 100)
        for name in ("Hazelnut syrup", "Caramel syrup"):
            self.stock(name, price="1", unit="ml", family="volume")
            self.counted(name, 50)
        self.stock("Garam masala", price="900", is_consumable=True)
        self.counted("Garam masala", 100)

    def daily_names(self):
        return set(
            StockItem.objects.filter(
                business=self.business, count_frequency=CountFrequency.DAILY
            ).values_list("name", flat=True)
        )

    def test_the_cafe_list_has_the_proteins_buns_and_cans_but_not_syrups_or_spices(self):
        self.seed_cafe()
        assign_daily_items(self.business)
        names = self.daily_names()
        for wanted in ("Chicken", "Chicken wings", "Burger buns", "Coke can", "Bread"):
            self.assertIn(wanted, names)
        self.assertNotIn("Hazelnut syrup", names)
        self.assertNotIn("Caramel syrup", names)
        self.assertNotIn("Garam masala", names)  # a consumable is never daily, however valuable
        self.assertEqual(len(names), 12)

    def test_the_list_is_never_longer_than_fifteen_or_shorter_than_eight(self):
        for n in range(30):
            self.stock(f"Chicken piece {n}", price="5")
        assign_daily_items(self.business)
        self.assertLessEqual(len(self.daily_names()), 15)
        StockItem.objects.all().delete()
        for n in range(5):
            self.stock(f"Thing {n}")
        assign_daily_items(self.business)
        self.assertEqual(len(self.daily_names()), 5)  # fewer items than the minimum: all of them
        for n in range(5, 12):
            self.stock(f"Thing {n}")  # no price, no history, no recipe
        assign_daily_items(self.business)
        self.assertGreaterEqual(len(self.daily_names()), 8)

    def test_an_unpriced_item_in_a_selling_dish_beats_one_in_no_dish(self):
        self.seed_cafe()
        self.stock("Pickle jar")  # no price, no history, no dish
        used = self.stock("Hot sauce")  # no price: ranked by the dishes that use it
        dish = SellItem.objects.create(
            business=self.business,
            name="Hot wrap",
            selling_price=Decimal("120"),
            created_by=self.owner,
        )
        SellItemIngredient.objects.create(sell_item=dish, stock_item=used, quantity=Decimal("20"))
        Sale.objects.create(
            business=self.business,
            sell_item=dish,
            business_date=timezone.localdate(),
            quantity=Decimal("30"),
            amount=Decimal("3600"),
            source=SaleSource.MANUAL,
            recorded_by=self.owner,
        )
        picks = pick_daily_items(self.business, list(StockItem.objects.filter(active=True)))
        self.assertIn(used.id, picks)
        self.assertNotIn(self.items["Pickle jar"].id, picks)

    def test_a_main_item_of_a_best_seller_is_always_picked(self):
        self.seed_cafe()
        sauce = self.stock("Special sauce", price="1")  # cheap: it would not make the list alone
        dish = SellItem.objects.create(
            business=self.business,
            name="Signature",
            selling_price=Decimal("200"),
            created_by=self.owner,
        )
        SellItemIngredient.objects.create(sell_item=dish, stock_item=sauce, quantity=Decimal("10"))
        Sale.objects.create(
            business=self.business,
            sell_item=dish,
            business_date=timezone.localdate(),
            quantity=Decimal("5"),
            amount=Decimal("1000"),
            source=SaleSource.MANUAL,
            recorded_by=self.owner,
        )
        assign_daily_items(self.business)
        self.assertIn("Special sauce", self.daily_names())

    def test_ek_never_changes_a_list_the_owner_saved_and_the_suggestion_saves_nothing(self):
        self.seed_cafe()
        ids = [self.items["Filler 0"].id, self.items["Filler 1"].id]
        self.api.post(f"{self.base}stock-items/count-frequency/", {"daily_ids": ids}, format="json")
        self.business.settings.refresh_from_db()
        self.assertIsNotNone(self.business.settings.daily_list_edited_at)
        res = self.api.get(f"{self.base}stock-items/count-frequency/")  # "Let EK suggest again"
        self.assertIn(self.items["Chicken"].id, res.json()["suggested_ids"])
        self.assertTrue(res.json()["saved_by_owner"])
        self.assertEqual(self.daily_names(), {"Filler 0", "Filler 1"})  # still not saved
        self.assertEqual(
            self.api.post(
                f"{self.base}stock-items/count-frequency/", {"auto": True}, format="json"
            ).status_code,
            400,
        )
        self.assertEqual(self.daily_names(), {"Filler 0", "Filler 1"})

    def test_changing_one_item_by_hand_also_stops_the_re_picking(self):
        self.seed_cafe()
        assign_daily_items(self.business)
        item = self.items["Hazelnut syrup"]  # weekly: moving it onto the daily list is a hand edit
        res = self.api.patch(
            f"{self.base}stock-items/{item.id}/", {"count_frequency": "daily"}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.business.settings.refresh_from_db()
        self.assertIsNotNone(self.business.settings.daily_list_edited_at)

    def test_the_report_changes_nothing(self):
        self.seed_cafe()
        before = self.daily_names()
        out = StringIO()
        call_command("daily_list_report", business=self.business.id, stdout=out)
        self.assertIn("Chicken", out.getvalue())
        self.assertEqual(self.daily_names(), before)


class ShelfGuessTests(TestCase):
    def test_the_shelf_guesses(self):
        cases = {
            "Chilli powder": "Dry store",
            "Garam masala": "Dry store",
            "Mixed spices": "Dry store",
            "Chicken masala": "Dry store",
            "Chicken patty": "Freezer",
            "Veg nuggets": "Freezer",
            "Veg momo": "Freezer",
            "French fries": "Freezer",
            "Frozen peas": "Freezer",
            "Banana": "Fridge",
            "Apple": "Fridge",
            "Watermelon": "Fridge",
            "Onion": "Dry store",
            "Potato": "Dry store",
            "Chicken": "Freezer",
            "Milk": "Fridge",
            "Coke can": "Drinks counter",
        }
        for name, shelf in cases.items():
            self.assertEqual(guess_area_name(name), shelf, name)

    def test_the_re_guess_skips_items_somebody_placed(self):
        owner = User.objects.create_user(mobile="9100009801", name="O", password="x-Pass-1")
        business = create_business(user=owner, name="Cafe", business_type="cafe")
        moved = StockItem.objects.create(
            business=business, name="Onion", unit="g", unit_family="weight", created_by=owner
        )
        loose = StockItem.objects.create(
            business=business, name="Banana", unit="g", unit_family="weight", created_by=owner
        )
        assign_missing_areas(business)
        areas = {a.name: a for a in business.storage_areas.all()}
        for item in (moved, loose):
            StockItem.objects.filter(id=item.id).update(storage_area=areas["Other"])
        StockItem.objects.filter(id=moved.id).update(storage_area_by_owner=True)
        reguess_areas(business)
        moved.refresh_from_db()
        loose.refresh_from_db()
        self.assertEqual(moved.storage_area.name, "Other")  # placed by hand: untouched
        self.assertEqual(loose.storage_area.name, "Fridge")  # EK's guess: moved to the new guess

    def test_moving_items_on_the_shelf_screen_marks_them_as_placed_by_hand(self):
        owner = User.objects.create_user(mobile="9100009802", name="O", password="x-Pass-1")
        business = create_business(user=owner, name="Cafe", business_type="cafe")
        api = APIClient()
        api.force_authenticate(owner)
        item = StockItem.objects.create(
            business=business, name="Banana", unit="g", unit_family="weight", created_by=owner
        )
        assign_missing_areas(business)
        freezer = business.storage_areas.get(name="Freezer")
        api.post(
            f"/api/v1/businesses/{business.id}/stock-items/storage-area/",
            {"ids": [item.id], "area": freezer.id},
            format="json",
        )
        item.refresh_from_db()
        self.assertTrue(item.storage_area_by_owner)
        reguess_areas(business)
        item.refresh_from_db()
        self.assertEqual(item.storage_area.name, "Freezer")
