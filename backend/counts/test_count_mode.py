"""The owner chooses what a count lists: every item ("full", the default) or a short daily list.
EK never switches the mode and never changes the list on its own."""

from counts.models import StockCount
from counts.test_counts_made_easy import NAMES, CountBase
from stock.models import CountFrequency, StockItem


class FullModeTests(CountBase):
    def setUp(self):
        super().setUp()
        # CountBase tests the short list; put the business back to the real default.
        self.settings.count_mode = "full"
        self.settings.save(update_fields=["count_mode"])
        self.set_weekly_day(today=False)

    def settings_url(self):
        return f"{self.base}settings/"

    def test_a_new_business_counts_everything_by_default(self):
        from accounts.models import User
        from businesses.creation import create_business

        other = create_business(
            user=User.objects.create_user(mobile="9100009701", name="P", password="x-Pass-1"),
            name="Fresh",
            business_type="cafe",
        )
        self.assertEqual(other.settings.count_mode, "full")

    def test_full_mode_lists_every_item_whatever_count_frequency_says(self):
        info = self.form()["list"]
        self.assertEqual(
            (info["mode"], info["default"], info["daily_count"], info["full_count"]),
            ("full", "full", 6, 6),
        )
        self.assertEqual(len(self.form()["items"]), 6)

    def test_a_full_count_ignores_count_frequency(self):
        # Three items are weekly (CountBase), yet a count in full mode must cover all six.
        self.assertEqual(self.post_count(NAMES[:3], list_kind="daily").status_code, 422)
        res = self.post_count(NAMES, list_kind="daily")  # even a "daily" request means everything
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(StockCount.objects.get(id=res.json()["id"]).lines.count(), 6)

    def test_switching_to_short_without_saving_the_picker_changes_no_item(self):
        before = dict(StockItem.objects.values_list("id", "count_frequency"))
        res = self.api.patch(self.settings_url(), {"count_mode": "short"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(dict(StockItem.objects.values_list("id", "count_frequency")), before)
        self.business.settings.refresh_from_db()
        self.assertIsNone(self.business.settings.daily_list_edited_at)

    def test_short_mode_lists_the_daily_items_on_an_ordinary_day(self):
        self.api.patch(self.settings_url(), {"count_mode": "short"}, format="json")
        info = self.form()["list"]
        self.assertEqual(
            (info["mode"], info["default"], info["daily_count"]), ("short", "daily", 3)
        )

    def test_saving_the_picker_sets_the_list_and_the_short_mode_together(self):
        ids = [self.items["Rice"].id, self.items["Flour"].id]
        res = self.api.post(
            f"{self.base}stock-items/count-frequency/", {"daily_ids": ids}, format="json"
        )
        self.assertEqual(res.json(), {"daily": 2})
        daily = set(
            StockItem.objects.filter(count_frequency=CountFrequency.DAILY).values_list(
                "name", flat=True
            )
        )
        self.assertEqual(daily, {"Rice", "Flour"})
        self.business.settings.refresh_from_db()
        self.assertEqual(self.business.settings.count_mode, "short")

    def test_choosing_everything_sets_full_at_once(self):
        self.api.post(
            f"{self.base}stock-items/count-frequency/",
            {"daily_ids": [self.items["Rice"].id]},
            format="json",
        )
        res = self.api.patch(self.settings_url(), {"count_mode": "full"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.business.settings.refresh_from_db()
        self.assertEqual(self.business.settings.count_mode, "full")

    def test_ek_never_changes_the_mode_or_the_list_by_itself(self):
        before = dict(StockItem.objects.values_list("id", "count_frequency"))
        # Opening the picker asks for a suggestion; it saves nothing.
        res = self.api.get(f"{self.base}stock-items/count-frequency/")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["suggested_ids"])
        self.assertEqual(dict(StockItem.objects.values_list("id", "count_frequency")), before)
        self.business.settings.refresh_from_db()
        self.assertEqual(self.business.settings.count_mode, "full")
        self.assertIsNone(self.business.settings.daily_list_edited_at)
