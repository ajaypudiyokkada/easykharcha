"""The landing page's A/B variant: the signup request may carry signup_variant ("a" or "b"); it is
stored on the new Business, and anything else is stored as blank.
Run with: python manage.py test accounts.test_signup_variant"""

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from businesses.models import Business


class SignupVariantTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()

    def signup(self, mobile, **extra):
        body = {
            "name": "Asha",
            "business_name": "Asha Cafe",
            "mobile": mobile,
            "password": "Strong-Pass-123",
            "consent": True,
            **extra,
        }
        res = self.client.post("/api/v1/auth/signup/", body, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        return Business.objects.get(created_by=User.objects.get(mobile=mobile))

    def test_variant_b_is_stored(self):
        self.assertEqual(self.signup("9100000201", signup_variant="b").signup_variant, "b")

    def test_variant_a_is_stored(self):
        self.assertEqual(self.signup("9100000202", signup_variant="a").signup_variant, "a")

    def test_other_values_are_blank(self):
        self.assertEqual(self.signup("9100000203", signup_variant="x").signup_variant, "")

    def test_missing_is_blank(self):
        self.assertEqual(self.signup("9100000204").signup_variant, "")
