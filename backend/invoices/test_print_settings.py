"""Step F3: print sizes for the Kitchen slip and the Bill. Run with:
python manage.py test invoices.test_print_settings"""

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from businesses.models import Access


class PrintSettingsTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100003000", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Print Cafe", business_type="cafe")
        self.url = f"/api/v1/businesses/{self.business.id}/invoice-settings/"
        self.api = APIClient()
        self.api.force_authenticate(self.owner)

    def test_defaults_for_a_business_that_already_exists(self):
        data = self.api.get(self.url).json()
        self.assertEqual(data["kitchen_slip_size"], "80")
        self.assertEqual(data["bill_print_size"], "80")
        self.assertFalse(data["auto_print_token"])

    def test_owner_saves_each_size_and_only_allowed_values(self):
        res = self.api.patch(
            self.url,
            {"kitchen_slip_size": "58", "bill_print_size": "a5", "auto_print_token": True},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        data = self.api.get(self.url).json()
        self.assertEqual(
            (data["kitchen_slip_size"], data["bill_print_size"], data["auto_print_token"]),
            ("58", "a5", True),
        )
        for field, bad in (
            ("kitchen_slip_size", "a4"),
            ("bill_print_size", "100"),
            ("bill_print_size", ""),
        ):
            res = self.api.patch(self.url, {field: bad}, format="json")
            self.assertEqual(res.status_code, 400, (field, bad))
        # Nothing was changed by the refused saves.
        self.assertEqual(self.api.get(self.url).json()["bill_print_size"], "a5")

    def test_only_the_settings_owner_can_change_them(self):
        manager = User.objects.create_user(mobile="9100003001", name="M", password="x-Pass-1")
        Access.objects.create(user=manager, business=self.business, role="manager")
        client = APIClient()
        client.force_authenticate(manager)
        self.assertEqual(client.get(self.url).status_code, 200)
        denied = client.patch(self.url, {"bill_print_size": "a4"}, format="json")
        self.assertEqual(denied.status_code, 403)
        outsider = User.objects.create_user(mobile="9100003002", name="X", password="x-Pass-1")
        stranger = APIClient()
        stranger.force_authenticate(outsider)
        self.assertEqual(
            stranger.patch(self.url, {"bill_print_size": "a4"}, format="json").status_code, 403
        )
