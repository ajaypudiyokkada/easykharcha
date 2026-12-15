"""Orders Phase 2: open orders (pay later), add-on tokens, cancel, settle, permissions.
Run with: python manage.py test orders.test_open_orders"""

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from businesses.models import Access, Business
from orders.models import DiningTable, KitchenNotice, Order, OrderItem, Token
from sales.models import Sale
from stock.models import SellItem


class OpenOrderBase(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            mobile="9100002001", name="Owner", password="x-Pass-1"
        )
        self.business = create_business(user=self.owner, name="Open Cafe", business_type="cafe")
        Business.objects.filter(pk=self.business.pk).update(plan="pro")
        self.business.refresh_from_db()
        row = self.business.settings
        row.kitchen_tokens_enabled = True
        row.open_orders_enabled = True
        row.save(update_fields=["kitchen_tokens_enabled", "open_orders_enabled"])
        self.bid = self.business.id
        self.biz = f"/api/v1/businesses/{self.bid}/"
        self.tea = SellItem.objects.create(
            business=self.business, name="Tea", selling_price=Decimal("100"), created_by=self.owner
        )
        self.cake = SellItem.objects.create(
            business=self.business, name="Cake", selling_price=Decimal("50"), created_by=self.owner
        )
        self.table = DiningTable.objects.create(business=self.business, name="Table 4")
        self.api = self.client_for(self.owner)
        self._n = 0

    def client_for(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def member(self, role, mobile, take_payment=False):
        user = User.objects.create_user(mobile=mobile, name=role, password="1234")
        Access.objects.create(
            user=user, business=self.business, role=role, can_take_payment=take_payment
        )
        return user

    def key(self):
        self._n += 1
        return f"open-{self._n}"

    def open_order(self, client=None, **extra):
        body = {
            "order_type": "dine_in",
            "table": self.table.id,
            "items": [
                {"sell_item": self.tea.id, "quantity": "2"},
                {"sell_item": self.cake.id, "quantity": "1"},
            ],
            "idempotency_key": self.key(),
        }
        body.update(extra)
        return (client or self.api).post(self.biz + "orders/open/", body, format="json")


class OpenOrderFlowTests(OpenOrderBase):
    def test_open_add_on_cancel_item_settle(self):
        first = self.open_order()
        self.assertEqual(first.status_code, 201, first.content)
        order_id = first.json()["order_id"]
        self.assertEqual(first.json()["token_display"], "T-001")
        order = Order.objects.get(id=order_id)
        self.assertEqual((order.status, order.mode, order.label), ("open", "open", "Table 4"))
        self.assertIsNone(order.invoice)

        # A second open order on the same table is allowed.
        self.assertEqual(self.open_order().status_code, 201)

        # Add items -> an Add-on token.
        add = self.api.post(
            self.biz + f"orders/{order_id}/items/",
            {
                "items": [{"sell_item": self.cake.id, "quantity": "1"}],
                "idempotency_key": self.key(),
            },
            format="json",
        )
        self.assertEqual(add.status_code, 201, add.content)
        addon = Token.objects.get(id=add.json()["token_id"])
        self.assertTrue(addon.is_addon)
        self.assertEqual(Decimal(add.json()["order_total"]), Decimal("300"))  # 200 + 50 + 50

        # Cancel one of the two teas (reduce), with a reason.
        tea_line = OrderItem.objects.get(order_id=order_id, name="Tea", status="active")
        cancel = self.api.post(
            self.biz + f"orders/{order_id}/items/{tea_line.id}/cancel/",
            {"reason": "wrong_order", "quantity": "1"},
            format="json",
        )
        self.assertEqual(cancel.status_code, 200, cancel.content)
        tea_line.refresh_from_db()
        self.assertEqual(tea_line.quantity, Decimal("1"))
        kept = OrderItem.objects.get(order_id=order_id, name="Tea", status="cancelled")
        self.assertEqual((kept.quantity, kept.cancel_reason), (Decimal("1"), "Wrong order"))
        self.assertEqual(kept.cancelled_by_id, self.owner.id)
        self.assertIsNotNone(kept.cancelled_at)
        notice = KitchenNotice.objects.get(business=self.business)
        self.assertEqual(notice.text, "Cancelled: 1 × Tea")
        self.assertEqual(notice.detail, "T-001 · Table 4 · Wrong order")

        # The kitchen board lists the notice; a cook can dismiss it.
        board = self.api.get(self.biz + "kitchen/tokens/").json()
        self.assertEqual([n["text"] for n in board["notices"]], [notice.text])
        self.assertEqual(
            self.api.post(self.biz + f"kitchen/notices/{notice.id}/dismiss/").status_code, 200
        )
        self.assertEqual(self.api.get(self.biz + "kitchen/tokens/").json()["notices"], [])

        # Bill & pay: warns first, because two tokens are still cooking.
        pay = {"payment": {"lines": [{"mode": "cash", "amount": "200"}]}}
        warn = self.api.post(self.biz + f"orders/{order_id}/settle/", pay, format="json")
        self.assertEqual(warn.status_code, 409)
        self.assertEqual(warn.json()["error"]["code"], "TOKENS_OPEN")
        self.assertIn("T-001", warn.json()["error"]["message"])

        done = self.api.post(
            self.biz + f"orders/{order_id}/settle/",
            {**pay, "confirm_open_tokens": True, "idempotency_key": self.key()},
            format="json",
        )
        self.assertEqual(done.status_code, 201, done.content)
        order.refresh_from_db()
        self.assertEqual(order.status, "closed")
        self.assertEqual(order.invoice_id, done.json()["invoice_id"])
        # Invoice lines: 1 tea + 2 cakes (the cancelled tea is not billed); total 200.
        invoice = order.invoice
        names = {line.name: line.quantity for line in invoice.lines.all()}
        self.assertEqual(names, {"Tea": Decimal("1"), "Cake": Decimal("2")})
        self.assertEqual(invoice.total, Decimal("200.00"))
        self.assertEqual(invoice.payment_status, "paid")
        # Stock/sales are recorded when the invoice is made.
        self.assertEqual(Sale.objects.filter(business=self.business).count(), 2)
        # The table is free again: no open order left on it except the second one we opened.
        self.assertEqual(Order.objects.filter(table=self.table, status="open").count(), 1)

    def test_part_paid_settle_closes_the_order(self):
        order_id = self.open_order().json()["order_id"]
        done = self.api.post(
            self.biz + f"orders/{order_id}/settle/",
            {
                "confirm_open_tokens": True,
                "customer_name": "Asha",
                "customer_phone": "9876543210",
                "payment": {"lines": [{"mode": "cash", "amount": "100"}]},
                "idempotency_key": self.key(),
            },
            format="json",
        )
        self.assertEqual(done.status_code, 201, done.content)
        order = Order.objects.get(id=order_id)
        self.assertEqual(order.status, "closed")
        self.assertEqual(order.invoice.payment_status, "part_paid")

    def test_settle_replay_with_the_same_key(self):
        order_id = self.open_order().json()["order_id"]
        body = {
            "confirm_open_tokens": True,
            "payment": {"lines": [{"mode": "cash", "amount": "250"}]},
            "idempotency_key": self.key(),
        }
        a = self.api.post(self.biz + f"orders/{order_id}/settle/", body, format="json")
        b = self.api.post(self.biz + f"orders/{order_id}/settle/", body, format="json")
        self.assertEqual((a.status_code, b.status_code), (201, 200))
        self.assertEqual(a.json()["invoice_id"], b.json()["invoice_id"])

    def test_settling_keeps_the_orders_own_type_and_the_name(self):
        """The order screen reads its type from the order, not from the last New order choice."""
        order_id = self.open_order(order_type="takeaway", table=None, label="Rahul").json()[
            "order_id"
        ]
        detail = self.api.get(self.biz + f"orders/{order_id}/").json()
        self.assertEqual(detail["order_type"], "takeaway")
        self.assertEqual(detail["label"], "Rahul")
        res = self.api.post(
            self.biz + f"orders/{order_id}/settle/",
            {
                "confirm_open_tokens": True,
                "customer_name": "Rahul",
                "payment": {"lines": [{"mode": "cash", "amount": "250"}]},
                "idempotency_key": self.key(),
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        order = Order.objects.get(id=order_id)
        self.assertEqual(order.order_type, "takeaway")
        self.assertEqual(order.invoice.customer_name, "Rahul")

    def test_cancel_whole_order(self):
        order_id = self.open_order().json()["order_id"]
        self.api.post(
            self.biz + f"orders/{order_id}/items/",
            {"items": [{"sell_item": self.cake.id, "quantity": "1"}]},
            format="json",
        )
        res = self.api.post(
            self.biz + f"orders/{order_id}/cancel/",
            {"reason": "changed_mind"},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        order = Order.objects.get(id=order_id)
        self.assertEqual(
            (order.status, order.cancel_reason), ("cancelled", "Customer changed mind")
        )
        self.assertEqual({t.status for t in order.tokens.all()}, {"cancelled"})
        self.assertEqual(set(order.items.values_list("status", flat=True)), {"cancelled"})
        self.assertEqual(KitchenNotice.objects.filter(business=self.business).count(), 2)
        # Cancelled orders are not "running", cannot take items and cannot be billed.
        running = self.api.get(self.biz + "orders/open/").json()["orders"]
        self.assertNotIn(order_id, [o["id"] for o in running])
        add = self.api.post(
            self.biz + f"orders/{order_id}/items/",
            {"items": [{"sell_item": self.tea.id, "quantity": "1"}]},
            format="json",
        )
        self.assertEqual(add.status_code, 400)
        settle = self.api.post(self.biz + f"orders/{order_id}/settle/", {}, format="json")
        self.assertEqual(settle.status_code, 400)

    def test_cancelling_every_item_of_a_token_cancels_the_token(self):
        order_id = self.open_order(items=[{"sell_item": self.tea.id, "quantity": "1"}]).json()[
            "order_id"
        ]
        line = OrderItem.objects.get(order_id=order_id)
        self.api.post(
            self.biz + f"orders/{order_id}/items/{line.id}/cancel/",
            {"reason": "out_of_stock"},
            format="json",
        )
        self.assertEqual(Token.objects.get(order_id=order_id).status, "cancelled")
        board = self.api.get(self.biz + "kitchen/tokens/").json()
        self.assertEqual(board["tokens"], [])

    def test_running_orders_list(self):
        order_id = self.open_order().json()["order_id"]
        data = self.api.get(self.biz + "orders/open/").json()
        row = next(o for o in data["orders"] if o["id"] == order_id)
        self.assertEqual(
            (row["label"], row["items_count"], row["total"]), ("Table 4", "3", "250.00")
        )
        self.assertEqual(row["tokens_in_kitchen"], 1)
        self.assertEqual(Decimal(data["total"]), Decimal("250"))

    def test_open_orders_must_be_switched_on(self):
        row = self.business.settings
        row.open_orders_enabled = False
        row.save(update_fields=["open_orders_enabled"])
        res = self.open_order()
        self.assertEqual(res.status_code, 400)

    def test_a_retried_send_makes_one_order(self):
        key = self.key()
        a = self.open_order(idempotency_key=key)
        b = self.open_order(idempotency_key=key)
        self.assertEqual((a.status_code, b.status_code), (201, 200))
        self.assertEqual(a.json()["order_id"], b.json()["order_id"])
        self.assertEqual(Order.objects.filter(business=self.business).count(), 1)


class OpenOrderPermissionTests(OpenOrderBase):
    def test_service_can_open_and_add_but_not_cancel_or_settle(self):
        service = self.member("service", "9100002010")
        client = self.client_for(service)
        made = self.open_order(client=client)
        self.assertEqual(made.status_code, 201, made.content)
        order_id = made.json()["order_id"]
        added = client.post(
            self.biz + f"orders/{order_id}/items/",
            {"items": [{"sell_item": self.cake.id, "quantity": "1"}]},
            format="json",
        )
        self.assertEqual(added.status_code, 201, added.content)
        item = OrderItem.objects.filter(order_id=order_id).first()
        self.assertEqual(
            client.post(
                self.biz + f"orders/{order_id}/items/{item.id}/cancel/",
                {"reason": "wrong_order"},
                format="json",
            ).status_code,
            403,
        )
        self.assertEqual(
            client.post(
                self.biz + f"orders/{order_id}/cancel/", {"reason": "wrong_order"}
            ).status_code,
            403,
        )
        self.assertEqual(client.post(self.biz + f"orders/{order_id}/settle/", {}).status_code, 403)
        # They can still read the menu and the running orders to do their job.
        self.assertEqual(client.get(self.biz + "sell-items/").status_code, 200)
        self.assertEqual(client.get(self.biz + "orders/open/").status_code, 200)

    def test_can_take_payment_lets_service_cancel_and_settle(self):
        service = self.member("service", "9100002011", take_payment=True)
        client = self.client_for(service)
        order_id = self.open_order(client=client).json()["order_id"]
        item = OrderItem.objects.filter(order_id=order_id).first()
        self.assertEqual(
            client.post(
                self.biz + f"orders/{order_id}/items/{item.id}/cancel/",
                {"reason": "other", "note": "spilled"},
                format="json",
            ).status_code,
            200,
        )
        done = client.post(
            self.biz + f"orders/{order_id}/settle/",
            {"confirm_open_tokens": True, "payment": {"lines": [{"mode": "cash", "amount": "50"}]}},
            format="json",
        )
        self.assertEqual(done.status_code, 201, done.content)

    def test_manager_can_do_everything_and_helpers_nothing(self):
        manager = self.client_for(self.member("manager", "9100002012"))
        order_id = self.open_order(client=manager).json()["order_id"]
        self.assertEqual(
            manager.post(
                self.biz + f"orders/{order_id}/cancel/", {"reason": "wrong_order"}, format="json"
            ).status_code,
            200,
        )
        helper = self.client_for(self.member("helper", "9100002013"))
        self.assertEqual(self.open_order(client=helper).status_code, 403)

    def test_reason_is_required_and_other_needs_words(self):
        order_id = self.open_order().json()["order_id"]
        self.assertEqual(
            self.api.post(self.biz + f"orders/{order_id}/cancel/", {}, format="json").status_code,
            400,
        )
        self.assertEqual(
            self.api.post(
                self.biz + f"orders/{order_id}/cancel/", {"reason": "other"}, format="json"
            ).status_code,
            400,
        )

    def test_team_flag_can_be_switched_by_the_owner(self):
        service = self.member("service", "9100002014")
        access = Access.objects.get(user=service, business=self.business)
        res = self.api.patch(
            self.biz + f"team/{access.id}/", {"can_take_payment": True}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(res.json()["can_take_payment"])


class CancelOneUnitTests(OpenOrderBase):
    """The exact request the app sends for "Cancel or reduce": a quantity as text, an empty note."""

    def test_cancel_one_of_two_like_the_app(self):
        order_id = self.open_order(items=[{"sell_item": self.tea.id, "quantity": "2"}]).json()[
            "order_id"
        ]
        line = OrderItem.objects.get(order_id=order_id)
        res = self.api.post(
            self.biz + f"orders/{order_id}/items/{line.id}/cancel/",
            {"reason": "changed_mind", "note": "", "quantity": "1"},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        line.refresh_from_db()
        self.assertEqual(line.quantity, Decimal("1"))
        kept = OrderItem.objects.get(order_id=order_id, status="cancelled")
        self.assertEqual(
            (kept.quantity, kept.cancel_reason), (Decimal("1"), "Customer changed mind")
        )
        detail = self.api.get(self.biz + f"orders/{order_id}/").json()
        self.assertEqual(detail["running_total"], "100.00")

    def test_the_locking_lookup_has_no_outer_join(self):
        # PostgreSQL rejects FOR UPDATE with a join on the nullable token side.
        from orders.open_orders import locked_item_query

        order = Order.objects.create(
            business=self.business, order_type="takeaway", mode="open", opened_by=self.owner
        )
        sql = str(locked_item_query(order, 1).query)
        self.assertNotIn("JOIN", sql)
