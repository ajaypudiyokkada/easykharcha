"""The owner's switch "Managers can edit menu, recipes and stock items"."""

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from audit.models import AuditLog
from businesses.creation import create_business
from businesses.models import Access, AccessRole
from stock.models import SellItem, SellItemIngredient, StockItem


class ManagersEditMenuTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100009900", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Cafe", business_type="cafe")
        self.base = f"/api/v1/businesses/{self.business.id}/"
        self.item = StockItem.objects.create(
            business=self.business,
            name="Paratha",
            unit="piece",
            unit_family="count",
            created_by=self.owner,
        )
        self.dish = SellItem.objects.create(
            business=self.business, name="Roll", selling_price=Decimal("100"), created_by=self.owner
        )
        SellItemIngredient.objects.create(
            sell_item=self.dish, stock_item=self.item, quantity=Decimal("1")
        )
        self.people = {}
        for role, mobile in (
            (AccessRole.MANAGER, "9100009901"),
            (AccessRole.HEAD_CHEF, "9100009902"),
        ):
            user = User.objects.create_user(mobile=mobile, name=role, password="x-Pass-1")
            Access.objects.create(user=user, business=self.business, role=role)
            client = APIClient()
            client.force_authenticate(user)
            self.people[role] = (user, client)
        self.owner_api = APIClient()
        self.owner_api.force_authenticate(self.owner)

    def switch(self, on):
        res = self.owner_api.patch(
            f"{self.base}settings/", {"managers_edit_menu": on}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.content)

    def attempts(self, client):
        """The three menu writes and reads the switch covers, as status codes."""
        return (
            client.get(f"{self.base}recipes/grid/").status_code,
            client.post(
                f"{self.base}sell-items/recipes/bulk/",
                {"recipes": [{"sell_item": self.dish.id, "lines": []}]},
                format="json",
            ).status_code,
            client.patch(
                f"{self.base}stock-items/{self.item.id}/", {"usual_price": "5"}, format="json"
            ).status_code,
        )

    def test_it_is_off_by_default_and_a_manager_gets_403(self):
        self.assertFalse(self.business.settings.managers_edit_menu)
        self.assertEqual(self.attempts(self.people[AccessRole.MANAGER][1]), (403, 403, 403))

    def test_switched_on_a_manager_can_edit_and_me_lists_the_permissions(self):
        self.switch(True)
        manager = self.people[AccessRole.MANAGER][1]
        codes = self.attempts(manager)
        self.assertEqual(codes[0], 200)
        self.assertEqual(codes[2], 200)
        self.assertNotEqual(codes[1], 403)
        me = manager.get("/api/v1/me/").json()
        perms = next(b for b in me["businesses"] if b["id"] == self.business.id)["permissions"]
        self.assertIn("sellitems.manage", perms)
        self.assertIn("stockitems.manage", perms)

    def test_switching_off_removes_access_at_once(self):
        manager = self.people[AccessRole.MANAGER][1]
        self.switch(True)
        self.assertEqual(manager.get(f"{self.base}recipes/grid/").status_code, 200)
        self.switch(False)
        self.assertEqual(manager.get(f"{self.base}recipes/grid/").status_code, 403)

    def test_other_roles_do_not_get_it(self):
        self.switch(True)
        self.assertEqual(self.attempts(self.people[AccessRole.HEAD_CHEF][1]), (403, 403, 403))

    def test_a_manager_still_cannot_touch_team_settings_or_business_details(self):
        self.switch(True)
        manager = self.people[AccessRole.MANAGER][1]
        self.assertEqual(
            manager.post(
                f"{self.base}team/",
                {"name": "X", "mobile": "9100009950", "role": "helper"},
                format="json",
            ).status_code,
            403,
        )
        for body in (
            {"managers_edit_menu": False},
            {"count_mode": "short"},
            {"spot_checks_enabled": False},
        ):
            self.assertEqual(
                manager.patch(f"{self.base}settings/", body, format="json").status_code, 403
            )
        self.assertEqual(
            manager.patch(f"{self.base[:-1]}/", {"name": "Hacked"}, format="json").status_code, 403
        )
        # The daily-items picker also changes the counting mode, so it stays with the owner.
        self.assertEqual(
            manager.post(
                f"{self.base}stock-items/count-frequency/", {"daily_ids": []}, format="json"
            ).status_code,
            403,
        )

    def test_only_the_owner_can_flip_the_switch(self):
        manager = self.people[AccessRole.MANAGER][1]
        res = manager.patch(f"{self.base}settings/", {"managers_edit_menu": True}, format="json")
        self.assertEqual(res.status_code, 403)

    def test_a_manager_cannot_delete_a_stock_item(self):
        self.switch(True)
        manager = self.people[AccessRole.MANAGER][1]
        res = manager.delete(f"{self.base}stock-items/{self.item.id}/")
        self.assertEqual(res.status_code, 403)

    def test_a_managers_edit_is_logged_and_reads_and_owner_edits_are_not(self):
        self.switch(True)
        owner = self.owner_api
        owner.patch(f"{self.base}stock-items/{self.item.id}/", {"usual_price": "4"}, format="json")
        manager_user, manager = self.people[AccessRole.MANAGER]
        manager.get(f"{self.base}recipes/grid/")
        self.assertFalse(AuditLog.objects.filter(action="manager.menu_edit").exists())
        res = manager.patch(
            f"{self.base}stock-items/{self.item.id}/", {"usual_price": "6"}, format="json"
        )
        self.assertEqual(res.status_code, 200)
        row = AuditLog.objects.get(action="manager.menu_edit")
        self.assertEqual((row.user_id, row.business_id), (manager_user.id, self.business.id))
        self.assertEqual(row.metadata["method"], "PATCH")
        self.assertIn(f"stock-items/{self.item.id}/", row.metadata["path"])
        self.assertIsNotNone(row.created_at)
        # A refused write leaves no row.
        manager.patch(f"{self.base}settings/", {"count_mode": "short"}, format="json")
        self.assertEqual(AuditLog.objects.filter(action="manager.menu_edit").count(), 1)

    def test_a_managers_normal_threshold_edit_is_not_logged_as_a_menu_edit(self):
        self.switch(True)
        _, manager = self.people[AccessRole.MANAGER]
        res = manager.patch(
            f"{self.base}stock-items/{self.item.id}/",
            {"low_stock_fixed_qty": "5"},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(AuditLog.objects.filter(action="manager.menu_edit").exists())
