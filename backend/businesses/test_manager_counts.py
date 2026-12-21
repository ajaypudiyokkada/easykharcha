"""A Manager counts stock and records wastage; deleting, deadlines and alert rules stay owner-only."""

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from businesses.models import Access, AccessRole
from businesses.permissions import PERMISSIONS
from stock.models import StockItem, Unit
from wastage.models import WastageReason


class ManagerCountsTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100008100", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Wings", business_type="restaurant")
        manager = User.objects.create_user(mobile="9100008101", name="M", password="x-Pass-1")
        Access.objects.create(user=manager, business=self.business, role=AccessRole.MANAGER)
        self.api = APIClient()
        self.api.force_authenticate(manager)
        self.base = f"/api/v1/businesses/{self.business.id}"
        self.item = StockItem.objects.create(
            business=self.business,
            name="Onion",
            unit=Unit.G,
            unit_family="weight",
            created_by=self.owner,
        )

    def test_the_manager_role_has_counts_and_wastage_but_not_the_owner_only_powers(self):
        perms = PERMISSIONS[AccessRole.MANAGER]
        self.assertLessEqual(
            {"counts.create", "counts.review", "counts.import", "wastage.create"}, perms
        )
        # Owner-only: deleting wastage, business settings (count deadlines, alert rules), the team.
        for owner_only in ("wastage.delete", "settings.manage", "business.manage", "team.manage"):
            self.assertNotIn(owner_only, perms)

    def test_a_manager_opens_the_count_form_and_saves_a_count(self):
        form = self.api.get(f"{self.base}/counts/form/?type=opening")
        self.assertEqual(form.status_code, 200, form.content)
        saved = self.api.post(
            f"{self.base}/counts/",
            {
                "type": "opening",
                "idempotency_key": "mgr-count-1",
                "lines": [{"stock_item": self.item.id, "state": "counted", "counted_qty": "2500"}],
            },
            format="json",
        )
        self.assertEqual(saved.status_code, 201, saved.content)

    def test_a_manager_records_wastage_but_cannot_delete_it(self):
        made = self.api.post(
            f"{self.base}/wastage/",
            {"stock_item": self.item.id, "quantity": "100", "reason": WastageReason.values[0]},
            format="json",
        )
        self.assertEqual(made.status_code, 201, made.content)
        entry_id = made.json()["id"]
        gone = self.api.delete(f"{self.base}/wastage/{entry_id}/")
        self.assertEqual(gone.status_code, 403, gone.content)

    def test_a_manager_cannot_change_business_settings(self):
        res = self.api.patch(f"{self.base}/", {"name": "Hijacked"}, format="json")
        self.assertEqual(res.status_code, 403, res.content)
        self.business.refresh_from_db()
        self.assertEqual(self.business.name, "Wings")

    def test_a_manager_can_open_the_tabs_list(self):
        row = self.business.settings
        row.guest_tabs_enabled = True
        row.save(update_fields=["guest_tabs_enabled"])
        self.assertEqual(self.api.get(f"{self.base}/tabs/").status_code, 200)
