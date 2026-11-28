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
DEFAULT_FIXTURE = "handwritten_sheet"
