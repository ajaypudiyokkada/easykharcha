"""Floor step: areas, table layout, migration to "Main", and the floor dashboard.
Run with: python manage.py test orders.test_floor_areas"""

import importlib
from decimal import Decimal

from django.apps import apps

from orders.models import Area, DiningTable, Order, Token

from .test_open_orders import OpenOrderBase


class AreaTests(OpenOrderBase):
    def test_area_crud_and_delete_only_when_empty(self):
        made = self.api.post(self.biz + "areas/", {"name": "Roof top"}, format="json")
        self.assertEqual(made.status_code, 201, made.content)
        area_id = made.json()["id"]
        # Same name, any case, is refused.
        self.assertEqual(
            self.api.post(self.biz + "areas/", {"name": "roof TOP"}, format="json").status_code, 400
        )
        renamed = self.api.patch(self.biz + f"areas/{area_id}/", {"name": "Terrace"}, format="json")
        self.assertEqual(renamed.json()["name"], "Terrace")
        # A table inside blocks deleting.
        table = self.api.post(self.biz + "tables/", {"name": "T1", "area": area_id}, format="json")
        self.assertEqual(table.status_code, 201, table.content)
        self.assertEqual(self.api.delete(self.biz + f"areas/{area_id}/").status_code, 400)
        table_id = table.json()["tables"][-1]["id"]
        self.api.patch(self.biz + f"tables/{table_id}/", {"is_active": False}, format="json")
        self.assertEqual(self.api.delete(self.biz + f"areas/{area_id}/").status_code, 204)
        self.assertFalse(Area.objects.filter(id=area_id).exists())

    def test_reorder_areas(self):
        a = self.api.post(self.biz + "areas/", {"name": "A"}, format="json").json()["id"]
        b = self.api.post(self.biz + "areas/", {"name": "B"}, format="json").json()["id"]
        self.api.patch(self.biz + f"areas/{b}/", {"move": "up"}, format="json")
        names = [x["name"] for x in self.api.get(self.biz + "areas/").json()]
        self.assertEqual(names.index("B") < names.index("A"), True)
        self.assertTrue(a)

    def test_only_the_owner_sets_up_areas(self):
        service = self.client_for(self.member("service", "9100003001"))
        self.assertEqual(
            service.post(self.biz + "areas/", {"name": "X"}, format="json").status_code, 403
        )
        # Service staff can read the floor layout they work with.
        self.assertEqual(service.get(self.biz + "areas/").status_code, 200)

    def test_migration_moves_existing_tables_to_main(self):
        DiningTable.objects.all().delete()
        for n in range(8):
            DiningTable.objects.create(business=self.business, name=f"Old {n}", sort_order=n)
        module = importlib.import_module("orders.migrations.0006_floor_areas")
        module.move_tables_to_main(apps, None)
        main = Area.objects.get(business=self.business, name="Main")
        rows = list(DiningTable.objects.filter(business=self.business).order_by("sort_order"))
        self.assertTrue(all(t.area_id == main.id for t in rows))
        self.assertEqual([(t.row, t.col) for t in rows[:7]], [(0, i) for i in range(6)] + [(1, 0)])
        renamed = self.api.patch(self.biz + f"areas/{main.id}/", {"name": "Ground"}, format="json")
        self.assertEqual(renamed.json()["name"], "Ground")


class TableLayoutTests(OpenOrderBase):
    def area(self):
        return self.api.get(self.biz + "areas/").json()[0]

    def test_new_table_takes_the_next_free_cell(self):
        area = self.area()
        res = self.api.post(
            self.biz + "tables/",
            {"name": "A1", "area": area["id"], "seats": 4, "shape": "round"},
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        table = next(t for t in res.json()["tables"] if t["name"] == "A1")
        taken = {(t["row"], t["col"]) for t in self.area()["tables"] if t["name"] != "A1"}
        self.assertNotIn((table["row"], table["col"]), taken)
        self.assertEqual((table["seats"], table["shape"]), (4, "round"))

    def test_a_cell_holds_one_table_and_tables_can_move(self):
        area = self.area()
        self.api.post(
            self.biz + "tables/",
            {"name": "P1", "area": area["id"], "row": 5, "col": 5},
            format="json",
        )
        clash = self.api.post(
            self.biz + "tables/",
            {"name": "P2", "area": area["id"], "row": 5, "col": 5},
            format="json",
        )
        self.assertEqual(clash.status_code, 400)
        other = self.api.post(self.biz + "areas/", {"name": "Garden"}, format="json").json()["id"]
        p1 = DiningTable.objects.get(business=self.business, name="P1")
        moved = self.api.patch(
            self.biz + f"tables/{p1.id}/", {"area": other, "row": 2, "col": 3}, format="json"
        )
        self.assertEqual(moved.status_code, 200, moved.content)
        self.assertEqual(
            (moved.json()["area"], moved.json()["row"], moved.json()["col"]), (other, 2, 3)
        )
        bad = self.api.patch(self.biz + f"tables/{p1.id}/", {"seats": 0}, format="json")
        self.assertEqual(bad.status_code, 400)


class FloorDashboardTests(OpenOrderBase):
    def dash(self, client=None):
        return (client or self.api).get(self.biz + "floor/dashboard/").json()

    def table_row(self, data, name):
        for area in data["areas"]:
            for table in area["tables"]:
                if table["name"] == name:
                    return table
        raise AssertionError(name)

    def make_ready_and_deliver(self, token_id, deliver=False):
        self.api.post(self.biz + f"kitchen/tokens/{token_id}/close/")
        if deliver:
            self.api.post(self.biz + f"floor/tokens/{token_id}/deliver/")

    def test_states_totals_and_summary(self):
        areas = self.api.get(self.biz + "areas/").json()  # makes "Main"
        self.assertTrue(areas)
        table2 = DiningTable.objects.create(
            business=self.business, name="Table 5", area_id=areas[0]["id"], row=0, col=1
        )
        data = self.dash()
        self.assertEqual(self.table_row(data, "Table 5")["state"], "free")
        self.assertEqual(data["summary"]["tables_busy"], 0)

        first = self.open_order().json()  # Table 4: 2 tea + 1 cake = 250
        data = self.dash()
        row = self.table_row(data, "Table 4")
        self.assertEqual(row["state"], "preparing")
        self.assertEqual(Decimal(row["orders"][0]["total"]), Decimal("250"))
        self.assertEqual(row["orders"][0]["items_count"], "3")
        self.assertEqual(row["orders"][0]["tokens"][0]["state"], "preparing")

        self.make_ready_and_deliver(first["token_id"])
        data = self.dash()
        self.assertEqual(self.table_row(data, "Table 4")["state"], "ready")
        self.assertEqual(data["summary"]["ready_to_serve"], 1)

        self.make_ready_and_deliver(first["token_id"], deliver=True)
        self.assertEqual(self.table_row(self.dash(), "Table 4")["state"], "served")

        # Printing the running bill marks it; more items clear it again.
        order_id = first["order_id"]
        self.assertEqual(
            self.api.post(self.biz + f"orders/{order_id}/bill-printed/").status_code, 200
        )
        self.assertEqual(self.table_row(self.dash(), "Table 4")["state"], "bill_printed")
        self.api.post(
            self.biz + f"orders/{order_id}/items/",
            {"items": [{"sell_item": self.cake.id, "quantity": "1"}]},
            format="json",
        )
        row = self.table_row(self.dash(), "Table 4")
        self.assertEqual(row["state"], "preparing")
        self.assertFalse(row["orders"][0]["bill_printed"])
        self.assertTrue(table2.id)

    def test_a_printed_bill_shows_even_while_the_kitchen_is_busy(self):
        self.api.get(self.biz + "areas/")  # makes "Main"
        first = self.open_order().json()
        self.assertEqual(
            self.api.post(self.biz + f"orders/{first['order_id']}/bill-printed/").status_code, 200
        )
        self.assertEqual(self.table_row(self.dash(), "Table 4")["state"], "bill_printed")
        self.make_ready_and_deliver(first["token_id"])
        row = self.table_row(self.dash(), "Table 4")
        self.assertEqual(row["state"], "bill_printed")
        self.assertEqual(row["orders"][0]["tokens"][0]["state"], "ready")

    def test_the_nav_badge_counts_running_orders(self):
        self.api.get(self.biz + "areas/")
        self.assertEqual(self.api.get(self.biz + "floor/count/").json()["running"], 0)
        self.open_order()
        self.assertEqual(self.api.get(self.biz + "floor/count/").json()["running"], 1)
        summary = self.dash()["summary"]
        self.assertEqual(summary["running_orders"], 1)

    def test_ready_count_ignores_tokens_of_billed_orders_and_billing_delivers_them(self):
        self.api.get(self.biz + "areas/")
        first = self.open_order().json()
        self.make_ready_and_deliver(first["token_id"])
        self.assertEqual(self.api.get(self.biz + "floor/count/").json()["ready"], 1)
        res = self.api.post(
            self.biz + f"orders/{first['order_id']}/settle/",
            {
                "payment": {"lines": [{"mode": "cash", "amount": "250"}]},
                "idempotency_key": "ready-count-settle-0001",
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(self.api.get(self.biz + "floor/count/").json()["ready"], 0)
        token = Token.objects.get(id=first["token_id"])
        self.assertIsNotNone(token.delivered_at)

    def test_two_orders_on_one_table_and_the_counter_strip(self):
        self.api.get(self.biz + "areas/")  # makes "Main" and places Table 4 in it
        self.open_order()
        second = self.open_order(items=[{"sell_item": self.cake.id, "quantity": "2"}]).json()
        self.api.post(self.biz + f"kitchen/tokens/{second['token_id']}/close/")
        takeaway = self.open_order(order_type="takeaway", table=None, label="Rahul").json()
        data = self.dash()
        row = self.table_row(data, "Table 4")
        self.assertEqual(len(row["orders"]), 2)
        self.assertEqual(row["state"], "ready")  # the most urgent order shows on the card
        self.assertEqual(
            sorted(Decimal(o["total"]) for o in row["orders"]), [Decimal("100"), Decimal("250")]
        )
        self.assertEqual([o["id"] for o in data["counter"]], [takeaway["order_id"]])
        self.assertEqual(data["counter"][0]["order_type"], "takeaway")
        self.assertEqual(data["summary"]["tables_busy"], 1)
        self.assertEqual(Decimal(data["summary"]["running_total"]), Decimal("600"))

    def test_service_staff_can_read_the_dashboard(self):
        self.api.get(self.biz + "areas/")
        self.open_order()
        service = self.client_for(self.member("service", "9100003002"))
        data = service.get(self.biz + "floor/dashboard/")
        self.assertEqual(data.status_code, 200)
        helper = self.client_for(self.member("helper", "9100003003"))
        self.assertEqual(helper.get(self.biz + "floor/dashboard/").status_code, 403)

    def test_a_closed_order_frees_the_table(self):
        self.api.get(self.biz + "areas/")
        order_id = self.open_order().json()["order_id"]
        self.api.post(
            self.biz + f"orders/{order_id}/settle/",
            {
                "confirm_open_tokens": True,
                "payment": {"lines": [{"mode": "cash", "amount": "250"}]},
            },
            format="json",
        )
        self.assertEqual(self.table_row(self.dash(), "Table 4")["state"], "free")
        self.assertEqual(Order.objects.get(id=order_id).status, "closed")


class FloorPolishTests(OpenOrderBase):
    def area(self):
        return self.api.get(self.biz + "areas/").json()[0]

    def test_add_several_tables_by_pattern_and_range(self):
        area = self.area()
        res = self.api.post(
            self.biz + "tables/",
            {"prefix": "T", "start": 1, "end": 5, "seats": 4, "area": area["id"]},
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()["added"], 5)
        made = DiningTable.objects.filter(business=self.business, name__regex=r"^T\d$")
        self.assertEqual(sorted(t.name for t in made), ["T1", "T2", "T3", "T4", "T5"])
        cells = {(t.row, t.col) for t in made}
        self.assertEqual(len(cells), 5)  # each in its own free cell
        self.assertTrue(all(t.seats == 4 and t.area_id == area["id"] for t in made))
        # A repeat adds nothing new and says so; a bad range is refused.
        again = self.api.post(
            self.biz + "tables/", {"prefix": "T", "start": 1, "end": 5}, format="json"
        )
        self.assertEqual((again.json()["added"], again.json()["skipped"]), (0, 5))
        self.assertEqual(
            self.api.post(
                self.biz + "tables/", {"prefix": "T", "start": 9, "end": 2}, format="json"
            ).status_code,
            400,
        )

    def test_reactivating_a_table_whose_cell_was_taken(self):
        area = self.area()
        first = self.api.post(
            self.biz + "tables/",
            {"name": "R1", "area": area["id"], "row": 7, "col": 7},
            format="json",
        )
        r1 = next(t for t in first.json()["tables"] if t["name"] == "R1")
        self.api.patch(self.biz + f"tables/{r1['id']}/", {"is_active": False}, format="json")
        self.api.post(
            self.biz + "tables/",
            {"name": "R2", "area": area["id"], "row": 7, "col": 7},
            format="json",
        )
        back = self.api.patch(self.biz + f"tables/{r1['id']}/", {"is_active": True}, format="json")
        self.assertEqual(back.status_code, 200, back.content)
        self.assertNotEqual((back.json()["row"], back.json()["col"]), (7, 7))
        # With a free cell it keeps its place.
        self.api.patch(self.biz + f"tables/{r1['id']}/", {"is_active": False}, format="json")
        r2 = DiningTable.objects.get(business=self.business, name="R2")
        self.api.patch(self.biz + f"tables/{r2.id}/", {"is_active": False}, format="json")
        again = self.api.patch(self.biz + f"tables/{r1['id']}/", {"is_active": True}, format="json")
        self.assertEqual(
            (again.json()["row"], again.json()["col"]), (back.json()["row"], back.json()["col"])
        )


class KitchenEarlierDaysTests(OpenOrderBase):
    def test_tokens_from_earlier_days_leave_the_board(self):
        old = self.open_order().json()
        today = self.open_order().json()
        Token.objects.filter(id=old["token_id"]).update(
            business_day=Token.objects.get(id=old["token_id"]).business_day.replace(year=2020)
        )
        board = self.api.get(self.biz + "kitchen/tokens/").json()
        self.assertEqual([t["id"] for t in board["tokens"]], [today["token_id"]])
        self.assertEqual([t["id"] for t in board["earlier"]], [old["token_id"]])
        self.assertEqual(board["earlier"][0]["business_day"][:4], "2020")
        self.assertEqual(self.api.get(self.biz + "kitchen/count/").json()["open"], 1)
        # The cook can still clear an old one.
        closed = self.api.post(self.biz + f"kitchen/tokens/{old['token_id']}/close/")
        self.assertEqual(closed.status_code, 200)
