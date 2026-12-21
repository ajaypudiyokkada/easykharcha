"""Step 79 (SC-3): reading an Excel (.xlsx) or CSV stock-count file, guessing and applying the column
mapping, building the template, and turning rows or photo readings into draft lines. Deterministic: no
AI, no database writes, and the uploaded file itself is never written to disk (only the parsed rows
go into the import's draft)."""

import csv
import io
import re
import zipfile
from decimal import Decimal

from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from rest_framework.exceptions import APIException

from ai.count_schema import looks_like_non_item
from invoices.normalize import normalize_name
from stock.units import MAJOR_UNIT_FOR_FAMILY, unit_family

from .brands import trusted_english
from .quantity import is_clear_unit, normalize_unit, parse_quantity, unit_word_key

MAX_SHEET_FILE_BYTES = 2 * 1024 * 1024
MAX_DATA_ROWS = 500
MAX_SHEETS = 5
MAX_COLUMNS = 30
MAX_CELL_CHARS = 120
MAX_UNZIPPED_BYTES = 20 * 1024 * 1024
PREVIEW_ROWS = 5
CSV_SNIFF_BYTES = 4096


class CountImportError(APIException):
    status_code = 400
    default_code = "INVALID_FILE"

    def __init__(self, code: str, message: str, status_code: int = 400):
        super().__init__(detail=message, code=code)
        self.status_code = status_code
        self.default_code = code


def wrong_file_type() -> CountImportError:
    return CountImportError(
        "WRONG_FILE_TYPE",
        "Use an .xlsx or .csv file, or a photo of the sheet. Save older Excel files (.xls, .xlsm) "
        "as .xlsx first.",
    )


def too_big() -> CountImportError:
    return CountImportError("TOO_BIG", "This file is too big. Use a smaller file or photo.")


# --- reading the file ---------------------------------------------------------------------------


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return ""
    if isinstance(value, float) and value == int(value) and abs(value) < 1e12:
        return str(int(value))
    if isinstance(value, Decimal) and value == value.to_integral():
        return str(int(value))
    return re.sub(r"\s+", " ", str(value)).strip()[:MAX_CELL_CHARS]


def _trim_row(cells) -> list[str]:
    row = [_cell_text(c) for c in list(cells)[:MAX_COLUMNS]]
    while row and not row[-1]:
        row.pop()
    return row


def _finish_sheet(name: str, rows: list[list[str]]) -> dict | None:
    while rows and not rows[-1]:
        rows.pop()
    non_blank = sum(1 for r in rows if any(r))
    if non_blank == 0:
        return None
    if non_blank > MAX_DATA_ROWS + 1:  # + a header row
        raise CountImportError(
            "TOO_MANY_ROWS",
            f"This sheet has more than {MAX_DATA_ROWS} rows. Split it into smaller files.",
        )
    return {"name": name, "rows": rows}


def read_xlsx(data: bytes) -> list[dict]:
    """The sheets of an .xlsx as [{"name", "rows": [[text, ...], ...]}] (blank rows kept as [] so row
    numbers match Excel). Cached cell values only: formulas are never evaluated, macros never run."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
            if sum(m.file_size for m in members) > MAX_UNZIPPED_BYTES:
                raise too_big()
            names = {m.filename.lower() for m in members}
            if any("vbaproject" in n for n in names):
                raise wrong_file_type()
            if "xl/workbook.xml" not in names:
                raise wrong_file_type()
    except zipfile.BadZipFile:
        raise wrong_file_type() from None
    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 - anything unreadable is simply "not a usable file"
        raise wrong_file_type() from None
    sheets = []
    try:
        for worksheet in workbook.worksheets:
            if len(sheets) >= MAX_SHEETS:
                break
            if getattr(worksheet, "sheet_state", "visible") != "visible":
                continue
            rows: list[list[str]] = []
            non_blank = 0
            for cells in worksheet.iter_rows(values_only=True):
                row = _trim_row(cells)
                rows.append(row)
                if any(row):
                    non_blank += 1
                if non_blank > MAX_DATA_ROWS + 2:
                    break  # stop early; _finish_sheet reports TOO_MANY_ROWS
                if len(rows) > MAX_DATA_ROWS * 4:
                    break  # a sheet that is mostly blank rows
            sheet = _finish_sheet(worksheet.title, rows)
            if sheet:
                sheets.append(sheet)
    finally:
        workbook.close()
    return sheets


def _decode_csv(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def read_csv(data: bytes) -> list[dict]:
    if b"\x00" in data[:1024]:
        raise wrong_file_type()
    text = _decode_csv(data)
    sample = text[:CSV_SNIFF_BYTES]
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
    except csv.Error:
        delimiter = max(",;\t", key=sample.count) if sample else ","
    rows = []
    for cells in csv.reader(io.StringIO(text), delimiter=delimiter):
        rows.append(_trim_row(cells))
        if len(rows) > MAX_DATA_ROWS * 4:
            break
    sheet = _finish_sheet("CSV", rows)
    return [sheet] if sheet else []


def read_file(data: bytes, filename: str) -> tuple[str, list[dict]]:
    """('xlsx'|'csv', sheets). Raises CountImportError for an unusable file."""
    lowered = (filename or "").lower()
    if lowered.endswith(".xlsx"):
        kind, sheets = "xlsx", read_xlsx(data)
    elif lowered.endswith(".csv"):
        kind, sheets = "csv", read_csv(data)
    else:
        raise wrong_file_type()
    if not sheets:
        raise CountImportError("NOTHING_FOUND", "There is nothing to read in this file.")
    return kind, sheets


# --- guessing the mapping -----------------------------------------------------------------------

_HEADER_WORDS = {
    "name": {
        "item name", "item", "items", "name", "product", "products", "particulars", "description",
        "stock item", "material", "ingredient", "item description",
    },
    "quantity": {
        "quantity", "qty", "count", "counted", "counted qty", "stock", "closing stock",
        "opening stock", "balance", "qty counted", "quantity counted", "on hand",
    },
    "unit": {"unit", "units", "uom", "unit of measure"},
    "category": {"category", "category optional", "group", "section", "type", "department"},
}  # fmt: skip


def _header_key(text: str) -> str:
    return normalize_name(text)


def _match_header(row: list[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    for index, cell in enumerate(row):
        key = _header_key(cell)
        for field, words in _HEADER_WORDS.items():
            if field not in found and key in words:
                found[field] = index
    return found


def guess_mapping(rows: list[list[str]]) -> tuple[int, dict[str, int]]:
    """(header_row 1-based, {"name": col, "quantity": col, "unit"?: col, "category"?: col}). Looks for
    a header row naming an item and a quantity column in the first 15 rows; failing that, falls back
    to "first text column = name, next mostly-numeric column = quantity" under the first filled row."""
    first_filled = next((i for i, r in enumerate(rows) if any(r)), 0)
    for index, row in enumerate(rows[:15]):
        found = _match_header(row)
        if "name" in found and "quantity" in found:
            return index + 1, found
    # Fallback: judge columns by their content.
    body = [r for r in rows[first_filled + 1 :] if any(r)][:30]
    width = max((len(r) for r in rows[first_filled : first_filled + 31]), default=0)
    name_col = quantity_col = None
    for col in range(width):
        values = [r[col] for r in body if col < len(r) and r[col]]
        if not values:
            continue
        numeric = sum(1 for v in values if parse_quantity(v).value is not None)
        if numeric / len(values) >= 0.6:
            if quantity_col is None and name_col is not None:
                quantity_col = col
        elif name_col is None:
            name_col = col
    guess: dict[str, int] = {}
    if name_col is not None:
        guess["name"] = name_col
    if quantity_col is not None:
        guess["quantity"] = quantity_col
    header_found = _match_header(rows[first_filled]) if rows else {}
    for field in ("unit", "category"):
        if field in header_found and header_found[field] not in guess.values():
            guess[field] = header_found[field]
    return first_filled + 1, guess


def preview_rows(rows: list[list[str]]) -> list[list[str]]:
    """The first filled rows (header included), for the mapping screen's preview."""
    return [r for r in rows if any(r)][:PREVIEW_ROWS]


# --- applying a mapping -------------------------------------------------------------------------


def _resolve_column(spec, header_cells: list[str], width: int) -> int | None:
    """A column given as 0-based index, a letter ("B"), or the header text."""
    if spec is None or spec == "":
        return None
    if isinstance(spec, bool):
        return None
    if isinstance(spec, int):
        return spec if 0 <= spec < max(width, MAX_COLUMNS) else None
    text = str(spec).strip()
    if text.isdigit():
        index = int(text)
        return index if 0 <= index < MAX_COLUMNS else None
    key = _header_key(text)
    for index, cell in enumerate(header_cells):
        if _header_key(cell) == key and key:
            return index
    if re.fullmatch(r"[A-Za-z]{1,2}", text):
        number = 0
        for ch in text.upper():
            number = number * 26 + ord(ch) - 64
        return number - 1 if 0 < number <= MAX_COLUMNS else None
    return None


def resolve_columns(columns: dict, rows: list[list[str]], header_row: int) -> dict[str, int]:
    header_cells = rows[header_row - 1] if 0 < header_row <= len(rows) else []
    width = max((len(r) for r in rows), default=0)
    resolved = {}
    for field in ("name", "quantity", "unit", "category"):
        index = _resolve_column((columns or {}).get(field), header_cells, width)
        if index is not None:
            resolved[field] = index
    return resolved


def _cell(row: list[str], index: int | None) -> str:
    return row[index] if index is not None and index < len(row) else ""


# A count unit can't really be 10.5 of: shown as "check this", never a block.
_COUNT_UNITS = {"piece", "packet", "tray"}


def _unit_fields(written_unit: str, quantity_text: str, parsed) -> tuple[str, str]:
    """(normalised unit, the unit exactly as written). A unit written with the number ("1.2 kg") wins
    over a separate unit field, because the quantity is in that unit; otherwise the separate field is
    normalised (p/Pc/pcs -> piece, Pact/pkt -> packet, gm -> g, ltr -> L ...)."""
    if parsed.unit_raw:
        found = re.search(re.escape(parsed.unit_raw), quantity_text or "", flags=re.IGNORECASE)
        return parsed.unit, found.group(0) if found else parsed.unit_raw
    written = (written_unit or "").strip()
    return normalize_unit(written), written


def _add_unit_flags(flags: list[str], quantity, unit: str) -> None:
    if quantity is not None and unit in _COUNT_UNITS and quantity != int(quantity):
        flags.append("fractional_count")


def lines_from_rows(
    rows: list[list[str]], header_row: int, columns: dict[str, int]
) -> tuple[list[dict], int]:
    """Draft lines from the rows under the header, plus how many rows were dropped (totals, headings,
    repeated header rows). A row with no item name is skipped silently."""
    lines: list[dict] = []
    dropped = 0
    seen: dict[str, int] = {}
    for row in rows[header_row:]:
        name = _cell(row, columns["name"]).strip()
        if not name:
            continue
        if looks_like_non_item(name):
            dropped += 1
            continue
        parsed = parse_quantity(_cell(row, columns["quantity"]))
        unit_cell = _cell(row, columns.get("unit")).strip()
        category = _cell(row, columns.get("category")).strip()
        flags = list(parsed.flags)
        quantity = _as_number(parsed.value)
        if unit_cell:
            unit, unit_raw = normalize_unit(unit_cell), unit_cell
        else:
            unit, unit_raw = _unit_fields("", _cell(row, columns["quantity"]), parsed)
        _add_unit_flags(flags, quantity, unit)
        key = normalize_name(name)
        if key in seen:
            flags.append("listed_twice")
            lines[seen[key]]["flags"] = sorted(set(lines[seen[key]]["flags"]) | {"listed_twice"})
        else:
            seen[key] = len(lines)
        lines.append(
            {
                "line_id": f"l{len(lines) + 1}",
                "name_as_written": name,
                "quantity": quantity,
                "unit_as_written": unit,
                "unit_as_written_raw": unit_raw,
                "section": category or None,
                "flags": flags,
                "confidence": 1.0,
            }
        )
    return lines, dropped


def _as_number(value: Decimal | None):
    if value is None:
        return None
    return int(value) if value == value.to_integral() else float(value)


def draft_counts(lines: list[dict], dropped: int) -> dict:
    return {
        "read": len(lines),
        "not_counted": sum(1 for ln in lines if "not_counted" in ln["flags"]),
        "needs_check": sum(
            1 for ln in lines if set(ln["flags"]) - {"not_counted", "decimal_comma", "listed_twice"}
        ),
        "dropped": dropped,
    }


def apply_mapping(draft: dict, body: dict) -> dict:
    """Re-applies a column mapping to the parsed rows held in `draft["_sheets"]` and returns the new
    ready draft. Raises MISSING_COLUMNS / NOTHING_FOUND (400) and leaves the stored draft alone."""
    sheets = {s["name"]: s["rows"] for s in draft.get("_sheets", [])}
    sheet_name = body.get("sheet") or draft.get("sheet")
    if sheet_name not in sheets:
        raise CountImportError("INVALID_MAPPING", "Choose one of the sheets in this file.")
    rows = sheets[sheet_name]
    try:
        header_row = int(body.get("header_row"))
    except (TypeError, ValueError):
        raise CountImportError(
            "INVALID_MAPPING", "Choose the row that holds the headings."
        ) from None
    if not 0 <= header_row <= len(rows):
        raise CountImportError("INVALID_MAPPING", "That heading row is not in this sheet.")
    columns = resolve_columns(body.get("columns") or {}, rows, header_row)
    if "name" not in columns or "quantity" not in columns:
        raise CountImportError(
            "MISSING_COLUMNS", "Choose which columns hold the item name and the quantity."
        )
    lines, dropped = lines_from_rows(rows, header_row, columns)
    if not lines:
        raise CountImportError("NOTHING_FOUND", "No items were found under those headings.")
    return {
        "source": "excel",
        "file_type": draft.get("file_type"),
        "sheet": sheet_name,
        "sheets": [s["name"] for s in draft["_sheets"]],
        "header_row": header_row,
        "columns": columns,
        "lines": lines,
        "sheet_date": None,
        "counts": draft_counts(lines, dropped),
        "_sheets": draft["_sheets"],
    }


def first_draft(kind: str, sheets: list[dict]) -> dict:
    """The needs_mapping draft returned by the upload: sheet names, the guessed mapping and a preview
    of the first rows, plus the parsed rows (underscore key, never sent to the app) so the mapping
    can be applied without a re-upload."""
    first = sheets[0]
    header_row, guessed = guess_mapping(first["rows"])
    return {
        "source": "excel",
        "file_type": kind,
        "sheets": [s["name"] for s in sheets],
        "sheet": first["name"],
        "header_row": header_row,
        "guessed_mapping": guessed,
        "mapping_confident": "name" in guessed and "quantity" in guessed,
        "preview": preview_rows(first["rows"]),
        "sheet_previews": {
            s["name"]: {
                "header_row": guess_mapping(s["rows"])[0],
                "guessed_mapping": guess_mapping(s["rows"])[1],
                "preview": preview_rows(s["rows"]),
            }
            for s in sheets
        },
        "_sheets": sheets,
    }


# --- photo draft --------------------------------------------------------------------------------


def lines_from_reading(reading_lines: list[dict]) -> tuple[list[dict], int]:
    """Draft lines from a (sanitised) photo reading: quantity text is parsed here (the model never does
    maths), crossed-out lines keep no quantity and are flagged, total / heading lines are dropped."""
    lines: list[dict] = []
    dropped = 0
    seen: dict[str, int] = {}
    for item in reading_lines:
        name = item["name_as_written"]
        if looks_like_non_item(name):
            dropped += 1
            continue
        written_unit = item["unit_as_written"]
        if item["crossed_out"]:
            quantity, flags = None, ["crossed_out"]
            unit, unit_raw = normalize_unit(written_unit), written_unit
        else:
            parsed = parse_quantity(item["quantity_text"])
            quantity, flags = _as_number(parsed.value), list(parsed.flags)
            unit, unit_raw = _unit_fields(written_unit, item["quantity_text"], parsed)
            _add_unit_flags(flags, quantity, unit)
        # Confidence is the lower of the name and quantity confidence. The unit counts only when it was
        # given in its own field AND the model says that written unit is unclear (< 0.5); a unit read
        # out of the quantity text, or no unit at all, never lowers it.
        scores = item.get("confidence") or {}
        parts = [scores[k] for k in ("name", "quantity") if k in scores]
        if written_unit and scores.get("unit", 1.0) < 0.5:
            parts.append(scores["unit"])
        confidence = min(parts) if parts else 1.0
        if quantity is not None and not item["crossed_out"] and confidence < 0.7:
            flags.append("low_confidence")
        key = normalize_name(name)
        if key in seen:
            flags.append("listed_twice")
            lines[seen[key]]["flags"] = sorted(set(lines[seen[key]]["flags"]) | {"listed_twice"})
        else:
            seen[key] = len(lines)
        line = {
            "line_id": f"l{len(lines) + 1}",
            "name_as_written": name,
            "quantity": quantity,
            "unit_as_written": unit,
            "unit_as_written_raw": unit_raw,
            # Only kg, g, L and ml are taken as written. Anything else ("PC", "pkt", no unit) is asked
            # about once per written word on the review; the word is the key of the owner's answer.
            "unit_clear": is_clear_unit(unit),
            "unit_word": unit_word_key(unit_raw),
            "section": item["section"],
            "flags": flags,
            "confidence": round(confidence, 2),
        }
        english = trusted_english(name, item.get("name_english"))
        if english:
            line["name_english"] = english
        lines.append(line)
    return lines, dropped


def merge_page_readings(readings: list[dict]) -> list[dict]:
    """The lines of several photographed pages as ONE list, in page order. A line that is exactly the
    same as one already taken from an earlier page (same name, quantity text and unit: the overlap
    between two photos) is dropped; a repeat inside one page is kept, as written."""
    seen: set[tuple[str, str, str]] = set()
    merged: list[dict] = []
    for reading in readings:
        page_keys: set[tuple[str, str, str]] = set()
        for line in reading["lines"]:
            key = (
                normalize_name(line["name_as_written"]),
                " ".join(str(line.get("quantity_text") or "").split()).lower(),
                " ".join(str(line.get("unit_as_written") or "").split()).lower(),
            )
            if key in seen:
                continue
            page_keys.add(key)
            merged.append(line)
        seen |= page_keys
    return merged


# --- template -----------------------------------------------------------------------------------


def build_template(business) -> bytes:
    """An .xlsx (built in memory, never stored) with the headings Item name / Quantity / Unit /
    Category (optional) and this business's own active items listed in the first column."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Stock Count"
    sheet.append(["Item name", "Quantity", "Unit", "Category (optional)"])
    for item in business.stock_items.filter(active=True).order_by("group", "name"):
        # Weight/volume items are counted in kg / L on paper, their stored unit is g / ml.
        unit = MAJOR_UNIT_FOR_FAMILY.get(unit_family(item.unit), item.unit)
        sheet.append([item.name, None, unit, item.group or None])
    for index, width in enumerate((34, 12, 10, 24), start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    help_sheet = workbook.create_sheet("How to fill")
    for text in (
        "Type the quantity you counted next to each item. Leave it blank if you did not count it.",
        "Write 0 if you counted and there is none. Write 2.5 or 1/2 for part amounts.",
        "Unit and Category are optional. You can add rows for items that are not listed.",
    ):
        help_sheet.append([text])
    help_sheet.column_dimensions["A"].width = 100
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
