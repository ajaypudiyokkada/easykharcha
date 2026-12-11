"""A team member logs in on the one login page with their mobile number and the PIN the Owner set.
Each role is created through the same Team endpoint the Team screen uses, then logs in through the
real login endpoint. Run with: python manage.py test accounts.test_team_pin_login"""

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from businesses.models import Business

PIN = "4827"
OWNER_PASSWORD = "Owner-Pass-123"


class TeamPinLoginTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = User.objects.create_user(
            mobile="9100000100", name="Owner", password=OWNER_PASSWORD
        )
        self.business = create_business(user=self.owner, name="Pin Cafe")
        Business.objects.filter(pk=self.business.pk).update(plan="pro")  # Pricing step 1: team size
        self.business.refresh_from_db()
        self.owner_client = APIClient()
        self.owner_client.force_authenticate(self.owner)
        self.anon = APIClient()

    def add_member(self, role, mobile, secret=PIN):
        body = {"mobile": mobile, "role": role, "name": f"{role} person", "secret": secret}
        res = self.owner_client.post(
            f"/api/v1/businesses/{self.business.id}/team/", body, format="json"
        )
        self.assertEqual(res.status_code, 201, res.content)

    def login(self, mobile, secret):
        return self.anon.post(
            "/api/v1/auth/login/", {"mobile": mobile, "secret": secret}, format="json"
        )

    def test_every_pin_role_can_log_in_with_the_pin(self):
        for index, role in enumerate(("head_chef", "helper", "service")):
            mobile = f"91000002{index:02d}"
            self.add_member(role, mobile)
            res = self.login(mobile, PIN)
            self.assertEqual(res.status_code, 200, f"{role}: {res.content}")
            self.assertIn("access", res.json())

    def test_manager_logs_in_with_their_password(self):
        # A Manager has a password, not a PIN, but uses the same login page.
        self.add_member("manager", "9100000300", secret="Manager-Pass-123")
        res = self.login("9100000300", "Manager-Pass-123")
        self.assertEqual(res.status_code, 200, res.content)

    def test_mobile_formats_and_wrong_pin(self):
        self.add_member("helper", "9100000400")
        for typed in ("9100000400", "+91 91000 00400", "+919100000400", " 9100000400 "):
            self.assertEqual(self.login(typed, PIN).status_code, 200, typed)
        bad = self.login("9100000400", "0000")
        self.assertEqual(bad.status_code, 401)
        self.assertEqual(
            self.login("9199999999", PIN).status_code, 401
        )  # unknown number: same answer
        self.assertEqual(
            bad.json()["error"]["message"], self.login("9199999999", PIN).json()["error"]["message"]
        )

    def test_owner_password_login_still_works(self):
        self.assertEqual(self.login("9100000100", OWNER_PASSWORD).status_code, 200)
        self.assertEqual(self.login("9100000100", "nope").status_code, 401)

    # ---- the cause of "the PIN the owner gave me does not work": a number that already had an account

    def team_url(self, suffix=""):
        return f"/api/v1/businesses/{self.business.id}/team/{suffix}"

    def test_removed_member_added_again_gets_the_new_pin(self):
        added = self.owner_client.post(
            self.team_url(),
            {"mobile": "9100000500", "role": "helper", "name": "Re Add", "secret": "4827"},
            format="json",
        ).json()
        self.owner_client.delete(self.team_url(f"{added['id']}/"))
        again = self.owner_client.post(
            self.team_url(),
            {"mobile": "9100000500", "role": "head_chef", "name": "Re Add", "secret": "1357"},
            format="json",
        )
        self.assertEqual(again.status_code, 201, again.content)
        self.assertFalse(again.json()["keeps_own_login"])
        self.assertEqual(self.login("9100000500", "1357").status_code, 200)
        self.assertEqual(self.login("9100000500", "4827").status_code, 401)

    def test_account_in_another_business_keeps_its_own_login(self):
        other = User.objects.create_user(
            mobile="9100000600", name="Other Owner", password="Their-Own-Pass-1"
        )
        create_business(user=other, name="Other Cafe")
        res = self.owner_client.post(
            self.team_url(),
            {"mobile": "9100000600", "role": "helper", "name": "Other", "secret": "2468"},
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        self.assertTrue(res.json()["keeps_own_login"])
        # Their own password still works and the typed PIN did not replace it.
        self.assertEqual(self.login("9100000600", "Their-Own-Pass-1").status_code, 200)
        self.assertEqual(self.login("9100000600", "2468").status_code, 401)
        # One number, two businesses: /me lists both so the app can offer a picker.
        token = self.login("9100000600", "Their-Own-Pass-1").json()["access"]
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        names = sorted(b["name"] for b in client.get("/api/v1/me/").json()["businesses"])
        self.assertEqual(names, ["Other Cafe", "Pin Cafe"])

    def test_platform_staff_account_is_never_overwritten(self):
        User.objects.create_user(
            mobile="9100000700", name="Staff", password="Staff-Pass-123", is_staff=True
        )
        res = self.owner_client.post(
            self.team_url(),
            {"mobile": "9100000700", "role": "helper", "name": "Staff", "secret": "2468"},
            format="json",
        )
        self.assertTrue(res.json()["keeps_own_login"])
        self.assertEqual(self.login("9100000700", "Staff-Pass-123").status_code, 200)
        self.assertEqual(self.login("9100000700", "2468").status_code, 401)

    def test_wrong_pins_lock_the_account_with_the_same_generic_answer(self):
        self.add_member("helper", "9100000800")
        codes = [self.login("9100000800", pin).status_code for pin in ("0000", "0001", "0002")]
        self.assertEqual(codes, [401, 401, 401])
        locked = self.login("9100000800", PIN)  # even the right PIN is refused while locked
        self.assertEqual(locked.status_code, 401)
        self.assertEqual(
            locked.json()["error"]["message"], "Mobile number or password or PIN is not right."
        )
