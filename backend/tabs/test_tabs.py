"""Guest tabs. Run with: python manage.py test tabs"""

from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from businesses.models import Access, AccessRole
from invoices.models import Invoice, StoredImage, StoredImageKind
from stock.models import SellItem
from tabs.models import Tab, TabPayment, TabStatus


class TabTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(mobile="9100007000", name="O", password="x-Pass-1")
        self.business = create_business(user=self.owner, name="Stay Cafe", business_type="cafe")
        row = self.business.settings
        row.guest_tabs_enabled = True
        row.save(update_fields=["guest_tabs_enabled"])
        self.item = SellItem.objects.create(
            business=self.business,
            name="Thali",
            selling_price=Decimal("100"),
            created_by=self.owner,
        )
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/v1/businesses/{self.business.id}/"
        self.n = 0

    def bill(self, tab, qty="1", expect=201):
        self.n += 1
        body = {
            "sale_date": timezone.localdate().isoformat(),
            "lines": [{"sell_item": self.item.id, "quantity": qty, "rate": "100"}],
            "idempotency_key": f"k{self.n}",
            "tab": tab,
        }
        res = self.api.post(self.base + "invoices/", body, format="json")
        self.assertEqual(res.status_code, expect, res.content)
        return res.json()

    def three_bills(self):
        first = self.bill({"guest": {"name": "Asha", "mobile": "", "room_ref": "Room 104"}})
        guest_id = Tab.objects.get(id=first["tab_info"]["id"]).guest_id
        second = self.bill({"guest_id": guest_id}, qty="2")
        third = self.bill({"guest_id": guest_id}, qty="3")
        return first, second, third, Tab.objects.get(guest_id=guest_id)

    def pay(self, tab, body, expect=201):
        res = self.api.post(self.base + f"tabs/{tab.id}/payments/", body, format="json")
        self.assertEqual(res.status_code, expect, res.content)
        return res.json()

    def proof(self):
        return StoredImage.objects.create(
            business=self.business,
            kind=StoredImageKind.PAYMENT_PROOF,
            path="x.jpg",
            sha256="a" * 64,
            size=10,
        )

    def test_a_bill_goes_on_the_tab_unpaid_and_the_guest_has_one_open_tab(self):
        first, second, third, tab = self.three_bills()
        self.assertEqual(first["payment_status"], "on_tab")
        self.assertEqual(Tab.objects.filter(guest=tab.guest, status="open").count(), 1)
        self.assertEqual(tab.number, "TAB-0001")
        self.assertEqual(Invoice.objects.filter(tab=tab).count(), 3)

    def test_part_payment_goes_to_the_oldest_bills_first(self):
        first, second, third, tab = self.three_bills()  # 100, 200, 300 = 600
        self.pay(tab, {"mode": "cash", "amount": "250"})
        status = {
            i.number: (i.payment_status, i.amount_paid) for i in Invoice.objects.filter(tab=tab)
        }
        self.assertEqual(status[first["number"]][0], "paid")
        self.assertEqual(status[second["number"]], ("part_paid", Decimal("150.00")))
        self.assertEqual(status[third["number"]][0], "on_tab")
        tab.refresh_from_db()
        self.assertEqual(tab.status, TabStatus.OPEN)
        detail = self.api.get(self.base + f"tabs/{tab.id}/").json()
        self.assertEqual(detail["balance"], "350.00")

    def test_settling_the_full_balance_closes_the_tab(self):
        _, _, _, tab = self.three_bills()
        self.pay(tab, {"mode": "cash", "amount": "600"})
        tab.refresh_from_db()
        self.assertEqual(tab.status, TabStatus.CLOSED)
        self.assertEqual(
            set(Invoice.objects.filter(tab=tab).values_list("payment_status", flat=True)), {"paid"}
        )

    def test_more_than_the_balance_is_refused(self):
        _, _, _, tab = self.three_bills()
        self.pay(tab, {"mode": "cash", "amount": "600.01"}, expect=400)
        self.assertEqual(Invoice.objects.filter(tab=tab, payment_status="paid").count(), 0)

    def test_non_cash_needs_a_proof_photo_and_no_reference(self):
        _, _, _, tab = self.three_bills()
        url = self.base + f"tabs/{tab.id}/payments/"
        # Without a proof: refused, and the message is about the photo, never a reference number.
        res = self.api.post(url, {"mode": "upi", "amount": "100"}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        body = res.content.decode()
        self.assertIn("Add a photo of the payment proof.", body)
        self.assertNotIn("reference", body.lower())
        # A reference alone is not enough either.
        res = self.api.post(url, {"mode": "upi", "amount": "100", "reference": "X"}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        # With a proof and no reference at all it saves, for every digital mode.
        for mode in ("upi", "card", "bank_transfer"):
            self.pay(tab, {"mode": mode, "amount": "10", "proof_id": self.proof().id})
        self.assertEqual(
            set(TabPayment.objects.filter(tab=tab).values_list("reference", flat=True)), {""}
        )

    def test_cash_needs_no_proof_and_no_reference(self):
        _, _, _, tab = self.three_bills()
        self.pay(tab, {"mode": "cash", "amount": "25"})
        self.assertEqual(TabPayment.objects.get(tab=tab).proof_id, None)

    def test_a_reference_that_is_sent_is_ignored(self):
        _, _, _, tab = self.three_bills()
        self.pay(
            tab, {"mode": "upi", "amount": "40", "reference": "UTR9", "proof_id": self.proof().id}
        )
        self.assertEqual(TabPayment.objects.get(tab=tab).reference, "")

    def test_an_old_payment_still_shows_its_reference_in_the_tab(self):
        _, _, _, tab = self.three_bills()
        TabPayment.objects.create(
            tab=tab, amount=Decimal("5"), mode="upi", reference="UTR-OLD", received_by=self.owner
        )
        detail = self.api.get(self.base + f"tabs/{tab.id}/").json()
        self.assertEqual([p["reference"] for p in detail["payments"]], ["UTR-OLD"])

    def test_the_payment_proof_is_for_the_owner_only_and_needs_a_proof(self):
        _, _, _, tab = self.three_bills()
        cash = self.pay(tab, {"mode": "cash", "amount": "50"})
        proof = self.proof()
        upi = self.pay(tab, {"mode": "upi", "amount": "100", "proof_id": proof.id})
        url = self.base + f"tabs/{tab.id}/payments/%s/proof/"
        # A cash payment has no proof.
        self.assertEqual(self.api.get(url % cash["payment_id"]).status_code, 404)
        # The owner is allowed (the stored file is a stub here, so it reports it as gone).
        self.assertNotEqual(self.api.get(url % upi["payment_id"]).status_code, 403)
        # Someone who is not on this business is refused.
        stranger = User.objects.create_user(mobile="9100007001", name="S", password="x-Pass-1")
        other = APIClient()
        other.force_authenticate(stranger)
        self.assertEqual(other.get(url % upi["payment_id"]).status_code, 403)

    def test_tab_bills_cannot_be_paid_on_their_own(self):
        first, _, _, _ = self.three_bills()
        res = self.api.post(
            self.base + f"invoices/{first['id']}/mark-paid/", {"mode": "cash"}, format="json"
        )
        self.assertEqual(res.status_code, 400, res.content)

    def test_everything_is_off_when_the_switch_is_off(self):
        row = self.business.settings
        row.guest_tabs_enabled = False
        row.save(update_fields=["guest_tabs_enabled"])
        self.bill({"guest": {"name": "Asha"}}, expect=400)
        self.assertEqual(self.api.get(self.base + "tabs/").status_code, 400)

    def test_a_new_guest_needs_a_name(self):
        self.bill({"guest": {"name": " ", "room_ref": "104"}}, expect=400)

    def test_collections_count_on_the_payment_date_by_mode(self):
        _, _, _, tab = self.three_bills()
        self.pay(tab, {"mode": "cash", "amount": "100"})
        day = timezone.localdate().isoformat()
        res = self.api.get(self.base + f"sales/day/?date={day}")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIn("100", str(res.json()))

    def test_search_bills_by_room_and_voiding_an_unpaid_tab_bill(self):
        first, _, _, tab = self.three_bills()
        found = self.api.get(self.base + "invoices/?q=Room 104").json()["results"]
        self.assertEqual(len(found), 3)
        manager = User.objects.create_user(mobile="9100007001", name="M", password="x-Pass-1")
        Access.objects.create(user=manager, business=self.business, role=AccessRole.MANAGER)
        mgr = APIClient()
        mgr.force_authenticate(manager)
        res = mgr.post(self.base + f"invoices/{first['id']}/void/", {"reason": "x"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        detail = self.api.get(self.base + f"tabs/{tab.id}/").json()
        self.assertEqual(detail["balance"], "500.00")
        self.assertEqual(detail["bill_count"], 2)

    def test_the_guest_search_lists_open_tabs_only(self):
        self.three_bills()
        res = self.api.get(self.base + "tabs/guests/?q=104").json()["results"]
        self.assertEqual([g["name"] for g in res], ["Asha"])
        self.assertEqual(self.api.get(self.base + "tabs/guests/?q=zzz").json()["results"], [])
