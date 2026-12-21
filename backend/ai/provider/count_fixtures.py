"""Canned stock-count sheet readings for AI_FAKE mode (Step 79, SC-3) — the shape the model's tool
call returns, so they go through the same schema harness as a real answer. `handwritten_sheet` is
a realistic handwritten kitchen sheet: headings, fractions, a mixed amount, a Hindi name, a crossed-out
line, a real zero, a blank dash, a repeated item and total / page lines the server guard must drop."""


def _line(name, qty, unit="", section=None, english=None, crossed=False, conf=0.9):
    return {
        "name_as_written": name,
        "name_english": english,
        "quantity_text": qty,
        "unit_as_written": unit,
        "section": section,
        "crossed_out": crossed,
        "confidence": {"name": conf, "quantity": conf, "unit": conf},
    }


FIXTURES = {
    "handwritten_sheet": {
        "readability": {"ok": True, "reason": ""},
        "sheet_date_printed": "12/03/26",
        "sheet_date": "2026-03-12",
        "lines": [
            _line("Onion", "5", "kg", "Vegetables"),
            _line("Tomato", "2½", "kg", "Vegetables"),
            _line("Green chilli", "1 kg 200 g", "", "Vegetables"),
            _line("प्याज़", "3", "kg", "Vegetables", english="Onion", conf=0.7),
            _line("Milk", "1/2", "L", "Dairy"),
            _line("Paneer", "-", "", "Dairy"),
            _line("Butter", "nil", "kg", "Dairy"),
            _line("Basmati rice", "1,200", "kg", "Dry store"),
            _line("Atta", "25", "kg", "Dry store", crossed=True),
            _line("Sugar", "5 or 6", "kg", "Dry store", conf=0.4),
            _line("Eggs", "2", "tray", "Dry store"),
            _line("Total", "62", ""),
            _line("Sheet 1", "", ""),
            _line("Kitchen", "", ""),
        ],
    },
    "unreadable": {
        "readability": {"ok": False, "reason": "blurred"},
        "sheet_date_printed": None,
        "sheet_date": None,
        "lines": [],
    },
    "empty": {
        "readability": {"ok": True, "reason": ""},
        "sheet_date_printed": None,
        "sheet_date": None,
        "lines": [_line("Total", "0", "")],
    },
}


def _l(name, qty, unit="", name_conf=0.9, qty_conf=0.9, unit_conf=0.5, section=None):
    """A line the way the real model returned them on the FOMO sheet: the unit usually sits inside
    quantity_text, unit_as_written is empty and its confidence is a flat 0.5."""
    return {
        "name_as_written": name,
        "name_english": None,
        "quantity_text": qty,
        "unit_as_written": unit,
        "section": section,
        "crossed_out": False,
        "confidence": {"name": name_conf, "quantity": qty_conf, "unit": unit_conf},
    }


# Step 80 (SC-3b): the structure of a real 29-line handwritten sheet (misspelt names, units written
# as Pc / P / Pact / "1.P", a mixed amount, a fractional piece count) with no personal data. The names
# and quantities from the real read are kept where they were shared; the rest are stand-ins of the
# same shape. Exactly three lines carry a real doubt: a name at 0.6, a quantity at 0.55, and a unit
# in its own field at 0.3.
FIXTURES["fomo_sheet"] = {
    "readability": {"ok": True, "reason": ""},
    "sheet_date_printed": None,
    "sheet_date": None,
    "lines": [
        _l("Chiken Tika", "1.2 kg"),
        _l("Chiken wigns", "2 kg"),
        _l("Chiken Tenders", "700 g"),
        _l("Schezwan Sauch", "10.5 Pc"),
        _l("Mayonnaise", "3 kg"),
        _l("Tomato Ketchup", "2 Pc"),
        _l("Soya Sauce", "1.5 L"),
        _l("Vinegar", "500 ml"),
        _l("Cooking Oil", "15 L"),
        _l("Refined Flour", "5 kg"),
        _l("Corn Flour", "2 kg"),
        _l("Bread Crumbs", "1 kg 200 g"),
        _l("Cheese Slice", "2", unit="pkt", unit_conf=0.3),
        _l("Mozzarella", "1.5 kg"),
        _l("Paneer", "800 g"),
        _l("Onion", "10 kg"),
        _l("Garlic", "500 g"),
        _l("Ginger", "1 kg"),
        _l("Green Chilli", "250 g", name_conf=0.6),
        _l("Coriander", "3 Pc"),
        _l("French Fries", "4 Pkt"),
        _l("Burger Bun", "30 P"),
        _l("Tea powder", "600 ml"),
        _l("Breatd", "3 Pact"),
        _l("Sugen", "2 kg"),
        _l("Salt", "1 kg"),
        _l("Black Pepper", "1/2 kg", qty_conf=0.55),
        _l("Fast up (mango)", "1.P"),
        _l("Coke Tin", "12 Pc"),
    ],
}

# Step 81 (SC-4): lines for the matching smoke check against a business with Chicken Tikka, Sprite
# (Canned), Water (1L), Fast up (Orange), Tea Powder (g), Sugar (kg), Salt (kg) and an unmentioned item.
FIXTURES["match_sheet"] = {
    "readability": {"ok": True, "reason": ""},
    "sheet_date_printed": None,
    "sheet_date": None,
    "lines": [
        _l("Chiken Tika", "1.2 kg"),
        _l("Sprite (Bottle)", "6 Pc"),
        _l("Water (0.5L)", "4 Pc"),
        _l("Fast up (Orange)", "10 Pc"),
        _l("Zorbian Dust", "3 kg"),
        _l("Tea powder", "600 ml"),
        _l("Sugar", "2 kg"),
        _l("Sugar", "1 kg"),
        _l("Salt", "4 Pc"),
        _l("Tika Chkn", "1 kg"),
    ],
}
# Step 87: names that are only a PART of an item, a typo of an item, and a plural.
FIXTURES["name_sheet"] = {
    "readability": {"ok": True, "reason": ""},
    "sheet_date_printed": None,
    "sheet_date": None,
    "lines": [
        {**_l("Chiken Tika", "1 kg"), "name_english": "Chicken Tikka"},
        _l("Chiken wigns", "2 kg"),
        _l("Tomatoes", "3 kg"),
        _l("Chickn Wn", "1 kg"),
        _l("Sprite (Bottle)", "2 Pc"),
    ],
}
# A sheet of names the business has never heard of (one of them makes the fake match call fail).
FIXTURES["mostly_new"] = {
    "readability": {"ok": True, "reason": ""},
    "sheet_date_printed": None,
    "sheet_date": None,
    "lines": [
        _l("Dragon Fruit", "2 kg"),
        _l("Star Anise", "100 g"),
        _l("FORCE_AI_MATCH_ERROR Thing", "5 Pc"),
        _l("Sugar", "1 kg"),
    ],
}


def _en(name, qty, english=None, unit=""):
    line = _l(name, qty, unit)
    line["name_english"] = english
    return line


# Count-sheet import fixes: lines of a real 37-line handwritten sheet (a bar and grill), as the model
# reads it with prompt v3: spelling fixed in name_english, brands kept (Fast&Up, never 7UP), units left
# inside the quantity text, no unit where none is written. Two pages so the multi-photo read is covered;
# page 2 repeats one page-1 line exactly (the overlap between two pictures).
FIXTURES["wings_page_1"] = {
    "readability": {"ok": True, "reason": ""},
    "sheet_date_printed": None,
    "sheet_date": None,
    "lines": [
        _en("Coffe Powder", "1 PC", "Coffee Powder"),
        _en("Tea Powder", "100 ML"),
        _en("BBQ Sauch", "6 PC", "BBQ Sauce"),
        _en("Nacho Cheese Sauch", "1 PC", "Nacho Cheese Sauce"),
        _en("Fast up (Fuel)", "14", "Fast&Up (Fuel)"),
        _en("Fast UP (Lemon)", "6", "Fast&Up (Lemon)"),
        _en("Fast up (orange)", "54", "Fast&Up (Orange)"),
    ],
}
FIXTURES["wings_page_2"] = {
    "readability": {"ok": True, "reason": ""},
    "sheet_date_printed": None,
    "sheet_date": None,
    "lines": [
        _en("Fast up (orange)", "54", "Fast&Up (Orange)"),
        _en("Coca Cola (Canned)", "36"),
        _en("Sprite (canned)", "33"),
        _en("Diet Coke", "84"),
        _en("Fanta", "7"),
        _en("Zero Coke", "2"),
        _en("Water (1L)", "196"),
        _en("Ketchup", "½ PC"),
        _en("Onion", "1 kg"),
        _en("Sugar", "100 ML"),
    ],
}
# A model that swaps a brand: the server drops the reading and keeps the name as written.
FIXTURES["wings_brand_swap"] = {
    "readability": {"ok": True, "reason": ""},
    "sheet_date_printed": None,
    "sheet_date": None,
    "lines": [_en("Fast up", "4", "7UP"), _en("Sprite", "3", "Fanta")],
}
DEFAULT_FIXTURE = "handwritten_sheet"
