"""Throwaway data for scripts/display_check.mjs, run inside `manage.py shell` against a TEMPORARY
database (never the real one). Makes one Pro business with the Kitchen add-on on, two floor areas, a
spread of table states, a cancelled-item notice, an old open token, stock, sales and wastage.

Login for the check: mobile 9100009999, password Disp-Check-1 (throwaway, test database only)."""

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.creation import create_business
from businesses.models import Business
from counts.models import CountLine, CountLineState, CountType, StockCount
from orders.models import Token
from purchases.models import Purchase, PurchaseLine
from stock.models import RecipeStatus, SellItem, SellItemIngredient, StockItem
from wastage.models import WastageEntry

owner = User.objects.create_user(mobile="9100009999", name="Display Owner", password="Disp-Check-1")
# A counts-only login for DISPLAY_AS=chef: mobile 9100009998, PIN 4829 (test database only).
chef = User.objects.create_user(mobile="9100009998", name="Display Chef", password="4829")
business = create_business(user=owner, name="Display Cafe", business_type="cafe")
from businesses.models import Access, AccessRole

Access.objects.create(user=chef, business=business, role=AccessRole.HEAD_CHEF)
import datetime as _dt

# A trial with 9 days left, so the amber payment banner shows on every screen the check opens.
Business.objects.filter(pk=business.pk).update(
    plan="pro",
    billing_status="trial",
    is_trial=True,
    plan_ends_at=timezone.now() + _dt.timedelta(days=9, hours=2),
)
business.refresh_from_db()
row = business.settings
row.kitchen_tokens_enabled = True
row.open_orders_enabled = True
row.default_order_mode = "ask"
row.save(update_fields=["kitchen_tokens_enabled", "open_orders_enabled", "default_order_mode"])

api = APIClient()
api.force_authenticate(owner)
biz = f"/api/v1/businesses/{business.id}/"
api.post(biz + "onboarding/complete/")

# Menu: 14 dishes in 3 groups.
dishes = []
for i, (name, group, price) in enumerate(
    [
        ("Butter naan", "Breads", 60),
        ("Garlic naan", "Breads", 70),
        ("Tandoori roti", "Breads", 25),
        ("Paneer tikka", "Starters", 240),
        ("Veg manchurian", "Starters", 180),
        ("Chicken 65", "Starters", 260),
        ("Dal makhani", "Mains", 220),
        ("Paneer butter masala", "Mains", 280),
        ("Veg biryani", "Mains", 240),
        ("Chicken biryani", "Mains", 300),
        ("Mango lassi", "Drinks", 90),
        ("Masala chai", "Drinks", 40),
        ("Fresh lime soda", "Drinks", 70),
        ("Gulab jamun", "Desserts", 80),
    ]
):
    dishes.append(
        SellItem.objects.create(
            business=business, name=name, selling_price=Decimal(price), group=group, created_by=owner
        )
    )
# Three sizes of one dish: offered on the Sizes screen as a group to link.
for name, price in [("Hot Wings 4 Wings", "160"), ("Hot Wings 6 Wings", "230"), ("Hot Wings 12 Wings", "440")]:
    SellItem.objects.create(
        business=business, name=name, selling_price=Decimal(price), group="Starters", created_by=owner
    )
# Turned-off dishes, never sold: What you sell shows Delete on each and "Delete all unused" on top.
for name, price in [("Buffalo Wings 6 Wings", "320"), ("Old special thali", "250"), ("Retired roll", "90")]:
    SellItem.objects.create(
        business=business, name=name, selling_price=Decimal(price), active=False, created_by=owner
    )
butter, garlic, roti, tikka = dishes[0], dishes[1], dishes[2], dishes[3]

# Stock: 14 items, bought recently, one counted.
stock = []
for i, name in enumerate(
    ["Flour", "Butter", "Paneer", "Chicken", "Rice", "Dal", "Oil", "Milk", "Mango pulp", "Tea leaves",
     "Sugar", "Lime", "Onion", "Tomato"]
):
    stock.append(
        StockItem.objects.create(
            business=business, name=name, unit="piece", unit_family="count", created_by=owner,
            group="Groceries & dry goods",
        )
    )
# One dish with a recipe, so switching it to "sold as bought" shows the "Remove its recipe?" ask.
SellItemIngredient.objects.create(sell_item=butter, stock_item=stock[0], quantity=Decimal("2"))
SellItem.objects.filter(id=butter.id).update(recipe_status=RecipeStatus.CONFIRMED)
# A long recipe (nine lines, one a consumable) so the card and editor show 3 main items + "Other items".
_salt = StockItem.objects.create(
    business=business, name="Table salt long", unit="g", unit_family="weight", created_by=owner
)
for _n, _item in enumerate([*stock[1:9], _salt]):
    SellItemIngredient.objects.create(sell_item=garlic, stock_item=_item, quantity=Decimal(10 + _n * 15))
SellItem.objects.filter(id=garlic.id).update(recipe_status=RecipeStatus.CONFIRMED)
# A "Don't track per dish" item: it must still show in the recipe pickers, tagged "shared".
StockItem.objects.create(
    business=business, name="Table salt", unit="g", unit_family="weight", created_by=owner,
    group="Groceries & dry goods", shared=True,
)
# A turned-off item that still owns its name (Barn fixes: adding it again brings it back).
StockItem.objects.create(
    business=business, name="Coffee powder", unit="g", unit_family="weight", created_by=owner,
    group="Groceries & dry goods", active=False,
)
now = timezone.now()
for i, item in enumerate(stock):
    purchase = Purchase.objects.create(
        business=business, purchase_date_time=now - timedelta(hours=i + 1),
        total_amount=Decimal("500"), recorded_by=owner,
    )
    PurchaseLine.objects.create(
        purchase=purchase, stock_item=item, quantity=Decimal(10 + i), unit_price=Decimal("50"),
        line_total=Decimal((10 + i) * 50),
    )
# Which count /count shows: DISPLAY_COUNT_STATE = starting (never counted), opening (counted before,
# none today) or closing (the default: today's opening is done).
import os
from datetime import timedelta as _td

for item in stock[:3]:
    item.group = "Dairy"
    item.save(update_fields=["group"])
stock[3].pack_size_base_qty = Decimal("12")
stock[3].pack_name = "crate"
stock[3].save(update_fields=["pack_size_base_qty", "pack_name"])
_state = os.environ.get("DISPLAY_COUNT_STATE", "closing")
from counts.business_day import business_date_for as _business_date_for

business.refresh_from_db()  # the seed sets the time zone through the API
if _state == "opening":
    # This state ends in Pacific/Pago_Pago (set last, below), so that is the zone whose business day counts.
    from zoneinfo import ZoneInfo as _ZoneInfo

    _bd = (
        now.astimezone(_ZoneInfo("Pacific/Pago_Pago")) - _td(hours=business.settings.day_starts_hour)
    ).date()
else:
    _bd = _business_date_for(business)  # today's business day (before 05:00 it is still yesterday)
if _state != "starting":
    count = StockCount.objects.create(
        business=business,
        count_type=CountType.OPENING,
        business_date=_bd - (_td(days=1) if _state == "opening" else _td(0)),
        counted_by=owner,
        deadline_at=now,
    )
    for item in stock[:6]:
        CountLine.objects.create(count=count, stock_item=item, counted_qty=Decimal("5"), state=CountLineState.COUNTED)
if _state == "opening":
    # Late deadlines, so today's opening count is still the next thing to do at any hour of the day.
    _settings = business.settings
    _settings.count_deadline_hour = 23
    _settings.closing_count_hour = 23
    _settings.save(update_fields=["count_deadline_hour", "closing_count_hour"])
    # Yesterday's closing count (3 hours ago): today's opening count starts from it, minus the wastage
    # and plus the purchases recorded since.
    _closing = StockCount.objects.create(
        business=business, count_type=CountType.CLOSING,
        business_date=_bd - _td(days=1), counted_by=owner, deadline_at=now,
    )
    StockCount.objects.filter(id=_closing.id).update(submitted_at=now - _td(hours=3))
    for item in stock[:8]:
        CountLine.objects.create(
            count=_closing, stock_item=item, counted_qty=Decimal("5"), state=CountLineState.COUNTED
        )
# Counting: the first 8 stock items are daily, the rest weekly; the shelves are guessed on first use.
StockItem.objects.filter(id__in=[i.id for i in stock[8:]]).update(count_frequency="weekly")
if _state == "closing":
    # Today's opening is done and the first sale was hours ago, so a spot check is due now; closing is
    # late in the day so it has not expired whatever time the check runs.
    _s = business.settings
    _s.closing_count_hour = 23
    _s.save(update_fields=["closing_count_hour"])
for i, item in enumerate(stock[:3]):
    WastageEntry.objects.create(
        business=business, stock_item=item, quantity=Decimal("2"), reason="spoiled",
        recorded_by=owner, unit_cost_at_entry=Decimal("50"),
    )

# Floor: Main (6 tables) and Roof top (one lone round table).
main = api.get(biz + "areas/").json()[0]
api.post(biz + "tables/", {"prefix": "Table ", "start": 1, "end": 6, "seats": 4, "area": main["id"]}, format="json")
roof = api.post(biz + "areas/", {"name": "Roof top"}, format="json").json()
api.post(biz + "tables/", {"name": "Roof 1", "area": roof["id"], "shape": "round", "seats": 2}, format="json")


def table_id(name):
    from orders.models import DiningTable

    return DiningTable.objects.get(business=business, name=name).id


def open_order(table=None, label="", order_type="dine_in", items=None):
    body = {
        "order_type": order_type,
        "items": items or [{"sell_item": butter.id, "quantity": "2"}, {"sell_item": tikka.id, "quantity": "1"}],
    }
    if table:
        body["table"] = table_id(table)
    if label:
        body["label"] = label
    return api.post(biz + "orders/open/", body, format="json").json()


t1 = open_order("Table 1")  # preparing
t2 = open_order("Table 2")  # ready
api.post(biz + f"kitchen/tokens/{t2['token_id']}/close/")
t3 = open_order("Table 3")  # served + bill printed
api.post(biz + f"kitchen/tokens/{t3['token_id']}/close/")
api.post(biz + f"floor/tokens/{t3['token_id']}/deliver/")
api.post(biz + f"orders/{t3['order_id']}/bill-printed/")
open_order("Table 4")
open_order("Table 4", items=[{"sell_item": garlic.id, "quantity": "3"}])  # two orders, one table
open_order(label="Rahul", order_type="takeaway")
open_order("Roof 1", items=[{"sell_item": roti.id, "quantity": "4"}])

# A cancelled item shows on the Kitchen board.
from orders.models import OrderItem

line = OrderItem.objects.filter(order_id=t1["order_id"], name="Butter naan").first()
api.post(biz + f"orders/{t1['order_id']}/items/{line.id}/cancel/", {"reason": "changed_mind", "quantity": "1"}, format="json")

# An old open token from an earlier day.
old = open_order("Table 5")
Token.objects.filter(id=old["token_id"]).update(business_day=timezone.localdate() - timedelta(days=35))

# Some billed sales today (invoices), through Bill & pay.
for table in ("Table 6",):
    made = open_order(table)
    api.post(
        biz + f"orders/{made['order_id']}/settle/",
        {"confirm_open_tokens": True, "payment": {"lines": [{"mode": "cash", "amount": "360"}]}},
        format="json",
    )
# Setup-flow screens: a finished menu scan (long dish names, to see the review rows) and a second scan
# whose EK setup run is "running" in the recipes stage (to see the progress lines).
from ai.models import EkSetupRun, EkSetupRunStatus, MenuScan

_long_menu = {
    "is_menu": True,
    "sections": [
        {
            "name": "Burgers & Rolls",
            "dishes": [
                {"name": "Crispy Fried Veg Burger With Cheese", "price": 149, "confidence": 0.95, "kind": "dish", "note": "", "variants": [], "existing": False},
                {"name": "Classic Fries", "price": 99, "confidence": 0.7, "kind": "dish", "note": "", "variants": [], "existing": False},
                {"name": "Crispy Veg Roll", "price": 89, "confidence": 0.9, "kind": "dish", "note": "", "variants": [], "existing": False},
                {"name": "Chocolate Brownie", "price": 120, "confidence": 0.9, "kind": "dish", "note": "", "variants": [], "existing": False, "suggested_kind": "bought"},
            ],
        }
    ],
}
_scan = MenuScan.objects.create(business=business, created_by=owner, status="done", temp_dir="x", result=_long_menu)
_scan2 = MenuScan.objects.create(business=business, created_by=owner, status="done", temp_dir="y", result=_long_menu)
EkSetupRun.objects.create(business=business, menu_scan=_scan2, status=EkSetupRunStatus.RUNNING, stage="recipes")
# A finished EK run (for Check recipes / setup summary): one dish with a main item, one with none.
_dishes = list(SellItem.objects.filter(business=business).order_by("id")[:2])
_scan3 = MenuScan.objects.create(business=business, created_by=owner, status="done", temp_dir="z", result=_long_menu)
EkSetupRun.objects.create(
    business=business,
    menu_scan=_scan3,
    status=EkSetupRunStatus.DONE,
    result={
        "best_sellers": [
            {"key": f"bs{i}", "dish_id": d.id, "name": d.name, "reason": "Popular", "preselected": True}
            for i, d in enumerate(_dishes)
        ],
        "bases": [],
        "families": [
            {
                "key": "f1",
                "name": "Breads",
                "members": [
                    {"dish_id": _dishes[0].id, "name": _dishes[0].name, "main_item": "Potato", "main_note": "sliced", "qty_display": "200 g"},
                    {"dish_id": _dishes[1].id, "name": _dishes[1].name, "main_item": "", "qty_display": ""},
                ],
                "bases_used": [],
                "other_ingredients": [{"name": "Oil", "written_as": "Refined oil", "note": "for frying", "display_qty": "10", "display_unit": "ml"}],
            }
        ],
        "ingredients": [
            {"key": "potato", "name": "Potato", "unit_family": "g", "low_stock_category": "perishables", "matched_item_id": None, "used_in": []},
            {"key": "oil", "name": "Oil", "unit_family": "ml", "low_stock_category": "dry_staples", "matched_item_id": None, "used_in": []},
        ],
        "estimate_note": "",
        "incomplete": False,
        "dishes_without_suggestion": [],
    },
)
print("SCANS", _scan.id, _scan2.id, _scan3.id)
# Guest tabs: the switch on, one guest with two bills on an open tab.
row.guest_tabs_enabled = True
row.save(update_fields=["guest_tabs_enabled"])
_dish = SellItem.objects.filter(business=business, active=True).first()
_tab_id = 0
_guest = {"guest": {"name": "Asha Verma", "mobile": "9876543210", "room_ref": "Room 104"}}
for _n in range(2):
    _made = api.post(
        biz + "invoices/",
        {
            "sale_date": timezone.localdate().isoformat(),
            "lines": [{"sell_item": _dish.id, "quantity": "2", "rate": str(_dish.selling_price)}],
            "idempotency_key": f"disp-tab-{_n}",
            "tab": _guest if _n == 0 else {"guest_id": _tab_guest},
        },
        format="json",
    )
    _tab_id = _made.json()["tab_info"]["id"]
    if _n == 0:
        from tabs.models import Tab

        _tab_guest = Tab.objects.get(id=_tab_id).guest_id
print("TAB", _tab_id)
# A read count sheet (the Wings sheet, two pages) waiting for review: units to ask about, a different
# powder that must not be matched, three Fast&Up lines that add up. No photo, no AI call.
from ai.count_schema import SheetReading
from ai.provider.count_fixtures import FIXTURES as _COUNT_FIXTURES
from ai.provider.errors import AiProviderCallError
from countimport.matching import match_draft_lines
from countimport.models import CountImportSource, CountImportStatus, StockCountImport
from countimport.sheets import draft_counts, lines_from_reading, merge_page_readings
from stock.models import Unit

for _name, _unit, _family in (
    ("Coffee powder", Unit.G, "weight"),
    ("Water bottle", Unit.BOTTLE, "count"),
    ("Fast & Up", Unit.PIECE, "count"),
    ("Canned drink", Unit.CAN, "count"),
):
    StockItem.objects.get_or_create(
        business=business,
        name=_name,
        defaults={"unit": _unit, "unit_family": _family, "created_by": owner},
    )


def _no_ai(lines, items):
    raise AiProviderCallError("display seed: no AI")


_readings = [
    SheetReading.model_validate(_COUNT_FIXTURES[k]).sanitized()
    for k in ("wings_page_1", "wings_page_2")
]
_merged = merge_page_readings(_readings)
_sheet_lines, _sheet_dropped = lines_from_reading(_merged)
match_draft_lines(business, _sheet_lines, provider=_no_ai, record=False)
_counts = draft_counts(_sheet_lines, _sheet_dropped)
_counts["duplicates_dropped"] = sum(len(r["lines"]) for r in _readings) - len(_merged)
_count_import = StockCountImport.objects.create(
    business=business,
    created_by=owner,
    source=CountImportSource.PHOTO,
    status=CountImportStatus.READY,
    finished_at=timezone.now(),
    draft={
        "source": "photo",
        "lines": _sheet_lines,
        "sheet_date": None,
        "sheet_date_printed": None,
        "counts": _counts,
        "pages": {"total": 2, "unreadable": []},
    },
)
print("COUNTIMPORT", _count_import.id)
from invoices.models import Invoice as _Invoice

print("BILLTOKEN", _Invoice.objects.filter(business=business).order_by("id").first().public_token)
if _state == "closing":
    # The first sale was hours ago, so a spot check is due now (done last: the bills above exist by here).
    from sales.models import Sale as _Sale

    _Sale.objects.filter(business=business).update(created_at=now - _td(hours=5))
print("SEED OK", business.id, t1["order_id"])

# The opening-count state ends with a time zone eleven hours behind UTC, so "now" is early in the business
# day whenever this runs (set last: the bills above are dated with the server's own date).
if _state == "opening":
    business.timezone = "Pacific/Pago_Pago"
    business.save(update_fields=["timezone"])
