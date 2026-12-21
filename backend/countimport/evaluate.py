"""Step 81 (SC-4): the stateless evaluation of a ready count-sheet draft — per-line unit state and flags,
the draft summary and the sheet-level checks. It saves nothing. The GET of an import and the evaluate
endpoint both call it, and so will the confirm step (SC-5), so what the owner sees is what is saved.

`decisions` (optional) are the owner's choices per line: item | new_item | skip | uncounted, plus edits
to quantity, unit and pack size (allowed here, unlike bills). A decision-free call evaluates the draft
as read."""

import hashlib
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace

from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from businesses.models import Access
from counts.business_day import business_date_for
from counts.models import StockCount
from counts.service import OLD_COUNT_DAYS, exceeds_absolute_limit, is_unusual
from invoices.normalize import normalize_name
from stock.models import LowStockCategory, Unit
from stock.units import (
    MAJOR_UNIT_FOR_FAMILY,
    UnitFamily,
    base_unit_for,
    convert_to_base,
    unit_family,
)

from .matching import rematch_name
from .models import CountUnitWord, StockCountImport
from .quantity import NO_UNIT_WORD, normalize_unit
from .sheets import _add_unit_flags, _as_number

DECISIONS = {"item", "new_item", "skip", "uncounted"}
# Flags that describe how the quantity text was read: dropped when the owner types a quantity.
_TEXT_FLAGS_KEPT_ON_EDIT = {"crossed_out"}
_GENERIC_PACK_UNITS = {"piece", "pack"}  # on a weight/volume item these mean "one pack"
NOT_ON_SHEET_NAMES = 10
# What an owner can answer to "what does PC mean on this sheet?".
UNIT_ANSWERS = ("piece", "pack", "packet", "bottle", "can", "box", "kg", "g", "L", "ml")


def is_owner(business, user) -> bool:
    return Access.objects.filter(user=user, business=business, role="owner").exists()


# --- decisions -----------------------------------------------------------------------------------


def _decimal(value, field: str, row: str) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise ValidationError({field: f"Line {row}: enter a number."}) from None
    if not number.is_finite() or number < 0:
        raise ValidationError({field: f"Line {row}: enter a number of 0 or more."})
    return number


def clean_decisions(raw, line_ids: set[str], items: dict, owner: bool) -> dict[str, dict]:
    if raw in (None, ""):
        return {}
    if not isinstance(raw, list):
        raise ValidationError({"lines": "Send the lines as a list."})
    cleaned: dict[str, dict] = {}
    for entry in raw:
        if not isinstance(entry, dict) or entry.get("line_id") not in line_ids:
            raise ValidationError({"lines": "A line is not part of this sheet."})
        line_id = entry["line_id"]
        decision = entry.get("decision")
        # A line the owner only renamed has a name and no decision yet.
        name_only = decision in (None, "") and str(entry.get("name") or "").strip() != ""
        if decision not in DECISIONS and not name_only:
            raise ValidationError(
                {"lines": f"Line {line_id}: choose item, new_item, skip or uncounted."}
            )
        out = {"decision": None if name_only else decision}
        edited = re.sub(r"\s+", " ", str(entry.get("name") or "")).strip()[:120]
        if edited:
            out["name"] = edited
        if decision == "item":
            item_id = entry.get("stock_item_id")
            if not isinstance(item_id, int) or item_id not in items:
                raise ValidationError(
                    {"lines": f"Line {line_id}: choose one of your own stock items."}
                )
            out["stock_item_id"] = item_id
        if decision == "new_item":
            if not owner:
                raise PermissionDenied("Only the owner can add a new stock item.")
            spec = entry.get("new_item") or {}
            name = str(spec.get("name") or "").strip()[:120]
            unit = spec.get("unit")
            category = spec.get("category") or spec.get("low_stock_category")
            if not name or unit not in Unit.values:
                raise ValidationError(
                    {"lines": f"Line {line_id}: a new item needs a name and a unit."}
                )
            if category not in (None, "") and category not in LowStockCategory.values:
                raise ValidationError({"lines": f"Line {line_id}: choose a valid category."})
            out["new_item"] = {"name": name, "unit": unit, "category": category or None}
        out["quantity"] = _decimal(entry.get("quantity"), "lines", line_id)
        unit_text = str(entry.get("unit") or "").strip()
        out["unit"] = normalize_unit(unit_text) if unit_text else None
        out["pack_size_base_qty"] = _decimal(entry.get("pack_size_base_qty"), "lines", line_id)
        cleaned[line_id] = out
    return cleaned


def clean_unit_words(raw, business) -> dict[str, str]:
    """{written unit word: unit} — what this business has answered before, overridden by the answers
    sent now. An answer that is not one of UNIT_ANSWERS is refused."""
    words = {w.word: w.unit for w in CountUnitWord.objects.filter(business=business)}
    if raw in (None, ""):
        return words
    if not isinstance(raw, dict):
        raise ValidationError({"unit_words": "Send the unit answers as a list of word and unit."})
    for word, unit in raw.items():
        unit = normalize_unit(str(unit or ""))
        if unit not in {normalize_unit(a) for a in UNIT_ANSWERS}:
            raise ValidationError({"unit_words": f"Choose a unit for '{word}'."})
        words[str(word)[:20]] = unit
    return words


# --- one line ------------------------------------------------------------------------------------


def _display_unit(unit: str) -> str:
    return MAJOR_UNIT_FOR_FAMILY.get(unit_family(unit), unit)


def _unit_state(subject, quantity, unit: str) -> dict:
    """ok | needs_quantity | needs_pack_size | unit_mismatch | missing_unit, from the SC-2 conversion."""
    if quantity is None:
        return {"unit_state": "needs_quantity"}
    if not unit:
        return {"unit_state": "missing_unit", "unit_suggestion": _display_unit(subject.unit)}
    written = unit
    if (
        subject.unit_family in (UnitFamily.WEIGHT, UnitFamily.VOLUME)
        and unit in _GENERIC_PACK_UNITS
    ):
        written = "packet"  # "2 pieces" of a kg item = 2 packs of the item's pack size
    elif unit == "packet" and subject.unit == "pack":
        written = "pack"
    result = convert_to_base(subject, Decimal(str(quantity)), written)
    if result.ok:
        return {"unit_state": "ok", "base_quantity": str(result.quantity)}
    if result.status == "needs_pack_size":
        return {"unit_state": "needs_pack_size", "message": result.message}
    return {
        "unit_state": "unit_mismatch",
        "message": result.message,
        "unit_suggestion": _display_unit(subject.unit),
    }


def _line_state(
    line: dict, decision: dict | None, items: dict, owner: bool, business, now, unit_words: dict
) -> dict:
    match = line["match"]
    decision = decision or {}
    chosen = decision.get("decision")
    item = None
    new_item = decision.get("new_item")
    if chosen == "item":
        item = items[decision["stock_item_id"]]
    elif chosen is None and match["status"] == "matched":
        item = items.get(match["stock_item_id"])
    effective = chosen or ("item" if item is not None else None)

    quantity = line.get("quantity")
    flags = list(line.get("flags", []))
    unit = line.get("unit_as_written") or ""
    if decision.get("quantity") is not None:
        quantity = _as_number(decision["quantity"])
        flags = [f for f in flags if f in _TEXT_FLAGS_KEPT_ON_EDIT]
    # A photographed sheet's unit is only used as written when it cannot mean two things (kg, g, L,
    # ml). "PC", "pkt" or no unit is the owner's call: one answer per written word, or one for this line.
    written_clear = line.get("unit_clear", True)
    unit_word = line.get("unit_word")
    answered_by = None
    if decision.get("unit"):
        unit, answered_by = decision["unit"], "line"
    elif not written_clear:
        answer = unit_words.get(unit_word or "")
        unit, answered_by = (answer, "word") if answer else ("", None)
    unit_unclear = not written_clear and answered_by is None
    flags = [f for f in flags if f != "fractional_count"]
    if not unit_unclear:
        _add_unit_flags(flags, quantity, unit)
    if match.get("variant_differs") and chosen is None:
        flags.append("variant_differs")

    pack_size = decision.get("pack_size_base_qty")
    subject = None
    # A check_match line is judged against the item it suggests (provisionally), so the owner sees
    # the unit state before picking; it only becomes `resolved` once they choose it.
    unit_item = item
    if unit_item is None and chosen is None and match["status"] == "check_match":
        unit_item = items.get(match["stock_item_id"])
    if unit_item is not None:
        saved = unit_item.pack_size_base_qty
        subject = SimpleNamespace(
            unit=unit_item.unit,
            unit_family=unit_item.unit_family,
            pack_size_base_qty=pack_size or saved,
        )
        if pack_size and saved and Decimal(pack_size) != Decimal(saved):
            flags.append("pack_size_differs")
    elif new_item:
        subject = SimpleNamespace(
            unit=base_unit_for(new_item["unit"]),
            unit_family=unit_family(new_item["unit"]),
            pack_size_base_qty=pack_size,
        )
        existing = next(
            (
                i
                for i in items.values()
                if normalize_name(i.name) == normalize_name(new_item["name"])
            ),
            None,
        )
        if existing:
            flags.append("new_item_name_exists")

    state: dict = {"unit_state": None}
    if effective not in ("skip", "uncounted"):
        if quantity is None:
            state = {"unit_state": "needs_quantity"}
        elif unit_unclear:
            state = {"unit_state": "unit_not_clear"}
        elif subject is not None:
            state = _unit_state(subject, quantity, unit)
    if state.get("unit_state") == "ok" and unit_item is not None:
        if is_unusual(business, unit_item, Decimal(state["base_quantity"]), now):
            flags.append("unusual_quantity")
    elif (
        state.get("unit_state") == "ok"
        and subject is not None
        and exceeds_absolute_limit(subject, Decimal(state["base_quantity"]))
    ):
        flags.append("unusual_quantity")

    suggestion = line.get("suggested_new_item")
    if suggestion is not None:
        suggestion = {**suggestion, "can_add": owner}
        if not owner:
            suggestion["message"] = "The owner must add this item."
    out = {
        "line_id": line["line_id"],
        "name_as_written": line["name_as_written"],
        "quantity": quantity,
        "unit_as_written": unit,
        "unit_as_written_raw": line.get("unit_as_written_raw", unit),
        "unit_clear": written_clear,
        "unit_word": unit_word,
        "unit_answered_by": answered_by,
        "section": line.get("section"),
        "confidence": line.get("confidence"),
        "match": match,
        "suggested_new_item": suggestion,
        "decision": effective,
        "resolved_stock_item_id": item.id if item is not None else None,
        "flags": flags,
        **state,
    }
    if line.get("name_english"):
        out["name_english"] = line["name_english"]
    if line.get("name_edited"):
        out["name_edited"] = True
    if new_item:
        out["new_item"] = new_item
    return out


# --- the whole sheet -----------------------------------------------------------------------------


def _signature(states: list[dict]) -> str:
    rows = sorted(
        f"{normalize_name(s['name_as_written'])}|{s['quantity']}"
        for s in states
        if s["quantity"] is not None and s["decision"] not in ("skip", "uncounted")
    )
    return hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()


def draft_signature(draft: dict) -> str:
    """The sheet's own fingerprint (normalised names + quantities as READ, before any edit or skip), so
    the same sheet is recognised however the owner treated it."""
    rows = sorted(
        f"{normalize_name(ln['name_as_written'])}|{ln.get('quantity')}"
        for ln in draft["lines"]
        if ln.get("quantity") is not None
    )
    return hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()


def _parse_date(value, label: str) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except ValueError:
        raise ValidationError({label: "Use a date like 2026-03-12."}) from None


def _check(code: str, severity: str, **data) -> dict:
    return {"code": code, "severity": severity, "data": data}


def sheet_checks(
    imp, business, draft: dict, states: list[dict], count_date, count_type
) -> list[dict]:
    checks: list[dict] = []
    today = business_date_for(business)
    if count_date is not None:
        if count_date > today:
            checks.append(_check("DATE_FUTURE", "block", count_date=str(count_date)))
        existing = StockCount.objects.filter(
            business=business, count_type=count_type, business_date=count_date
        ).first()
        if existing is not None:
            checks.append(
                _check(
                    "COUNT_EXISTS",
                    "block",
                    count_id=existing.id,
                    count_date=str(existing.business_date),
                    count_type=existing.count_type,
                )
            )
        if count_date <= today and (today - count_date).days > OLD_COUNT_DAYS:
            checks.append(
                _check(
                    "DATE_OLD", "warn", count_date=str(count_date), days=(today - count_date).days
                )
            )

    confirmed = StockCountImport.objects.filter(business=business, status="confirmed").exclude(
        id=imp.id
    )
    if imp.source == "photo" and imp.file_sha256:
        earlier = confirmed.filter(file_sha256=imp.file_sha256).order_by("-id").first()
        if earlier is not None:
            count = earlier.confirmed_count
            checks.append(
                _check(
                    "SAME_PHOTO",
                    "warn",
                    import_id=earlier.id,
                    count_id=count.id if count else None,
                    count_date=str(count.business_date) if count else None,
                    needs_add_anyway=True,
                )
            )
    signature = draft_signature(draft)
    earlier_sheet = confirmed.filter(sheet_signature=signature).order_by("-id").first()
    if earlier_sheet is not None:
        count = earlier_sheet.confirmed_count
        checks.append(
            _check(
                "POSSIBLE_DUPLICATE_SHEET",
                "warn",
                import_id=earlier_sheet.id,
                count_id=count.id if count else None,
                count_date=str(count.business_date) if count else None,
                needs_add_anyway=True,
            )
        )
    lines = draft["lines"]
    unmatched = sum(1 for ln in lines if ln["match"]["status"] in ("new_item", "unmatched"))
    if lines and unmatched * 2 > len(lines):
        checks.append(_check("MANY_UNMATCHED", "warn", unmatched=unmatched, lines=len(lines)))
    if not draft.get("sheet_date"):
        checks.append(_check("NO_SHEET_DATE", "info"))
    if not StockCount.objects.filter(business=business).exists():
        checks.append(
            _check("FIRST_COUNT", "info", suggested_type="opening", label="Starting stock")
        )
    order = {"block": 0, "warn": 1, "info": 2}
    return sorted(checks, key=lambda c: order[c["severity"]])


def _group_totals(states: list[dict], items: dict) -> None:
    """Several sheet lines on ONE stock item are added together ("3 lines add up to 126"). Each line is
    already in the item's own unit (an unclear or mismatched line has no quantity yet), so the total is
    only given once every line in the group is fine."""
    groups: dict[int, list[dict]] = {}
    for state in states:
        if state["decision"] == "item" and state["resolved_stock_item_id"] is not None:
            groups.setdefault(state["resolved_stock_item_id"], []).append(state)
    for item_id, group in groups.items():
        if len(group) < 2:
            continue
        ready = all(st.get("unit_state") == "ok" for st in group)
        total = sum((Decimal(st["base_quantity"]) for st in group), Decimal(0)) if ready else None
        for state in group:
            state["group_total"] = {
                "lines": len(group),
                "total": format(total.normalize(), "f") if total is not None else None,
                "unit": items[item_id].unit,
            }


def _unit_questions(states: list[dict], unit_words: dict, remembered: dict) -> list[dict]:
    """One question per written unit word that is not clear ("PC"), with the lines it covers, the
    answer in use and the one remembered from an earlier sheet. A line the owner fixed on its own
    is no longer part of the question."""
    questions: dict[str, dict] = {}
    for state in states:
        if state.get("unit_clear", True) or state["decision"] in ("skip", "uncounted"):
            continue
        if state.get("unit_answered_by") == "line":
            continue
        word = state.get("unit_word") or NO_UNIT_WORD
        question = questions.setdefault(
            word,
            {
                "word": word,
                "written": state.get("unit_as_written_raw") or "",
                "lines": 0,
                "answer": unit_words.get(word),
                "remembered": remembered.get(word),
            },
        )
        question["lines"] += 1
        if not question["written"] and state.get("unit_as_written_raw"):
            question["written"] = state["unit_as_written_raw"]
    return list(questions.values())


def evaluate_import(
    imp, business, user, *, count_date=None, count_type=None, decisions=None, unit_words=None
) -> dict:
    """The recomputed per-line states, the summary and the sheet checks for a READY import."""
    draft = imp.draft
    owner = is_owner(business, user)
    items = {i.id: i for i in business.stock_items.filter(active=True)}
    line_ids = {ln["line_id"] for ln in draft["lines"]}
    chosen = clean_decisions(decisions, line_ids, items, owner)
    remembered = {w.word: w.unit for w in CountUnitWord.objects.filter(business=business)}
    words = clean_unit_words(unit_words, business)
    now = timezone.now()

    # A corrected name is matched again (no AI call) before the line is judged.
    sheet_lines = [
        rematch_name(business, line, chosen[line["line_id"]]["name"])
        if chosen.get(line["line_id"], {}).get("name")
        else line
        for line in draft["lines"]
    ]
    states = [
        _line_state(line, chosen.get(line["line_id"]), items, owner, business, now, words)
        for line in sheet_lines
    ]

    by_item: dict[int, list[str]] = {}
    for state in states:
        if state["resolved_stock_item_id"] is not None:
            by_item.setdefault(state["resolved_stock_item_id"], []).append(state["line_id"])
    for state in states:
        item_id = state["resolved_stock_item_id"]
        if item_id is not None and len(by_item[item_id]) > 1:
            if "listed_twice" not in state["flags"]:
                state["flags"].append("listed_twice")
            state["listed_twice_with"] = [i for i in by_item[item_id] if i != state["line_id"]]

    _group_totals(states, items)
    mentioned = set(by_item)
    not_on_sheet = [i for item_id, i in items.items() if item_id not in mentioned]
    summary = {
        "lines_read": len(states),
        "matched": sum(1 for s in states if s["decision"] == "item"),
        "to_check": sum(
            1 for s in states if s["decision"] is None and s["match"]["status"] == "check_match"
        ),
        "new": sum(
            1
            for s in states
            if s["decision"] == "new_item"
            or (s["decision"] is None and s["match"]["status"] == "new_item")
        ),
        "needs_quantity": sum(1 for s in states if s.get("unit_state") == "needs_quantity"),
        "unit_not_clear": sum(1 for s in states if s.get("unit_state") == "unit_not_clear"),
        "skipped": sum(1 for s in states if s["decision"] in ("skip", "uncounted")),
        # Items not on the sheet stay UNCOUNTED, never zero.
        "not_on_sheet": {
            "count": len(not_on_sheet),
            "first_names": sorted(i.name for i in not_on_sheet)[:NOT_ON_SHEET_NAMES],
        },
    }

    type_value = count_type or "opening"
    if type_value not in ("opening", "closing"):
        raise ValidationError({"count_type": "Choose opening or closing."})
    date_value = _parse_date(count_date, "count_date") or _parse_date(
        draft.get("sheet_date"), "sheet_date"
    )
    checks = sheet_checks(imp, business, draft, states, date_value, type_value)
    return {
        "count_date": str(date_value) if date_value else None,
        "count_type": type_value,
        "lines": states,
        "summary": summary,
        "checks": checks,
        "unit_questions": _unit_questions(states, words, remembered),
        "unit_words": words,
        "blocked": any(c["severity"] == "block" for c in checks),
    }
