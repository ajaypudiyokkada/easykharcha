"""Step 82 (SC-5): confirming a read count sheet into a real stock count. The server is the judge: the
SC-4 `evaluate_import` is run on the submitted decisions and every rule is checked against ITS result,
never against what the client says it saw. One transaction, all or nothing (new items, the count, pack
sizes, aliases, the photo, the import row, the audit entries)."""

import logging
from dataclasses import dataclass
from decimal import Decimal

from django.db import DatabaseError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from audit.log import log_action
from counts.business_day import business_date_for
from counts.exceptions import CountExists, CountValidationError
from counts.models import CountLineState, CountSource, StockCount
from counts.service import clean_idempotency_key, create_count, is_unusual
from invoices.models import StoredImage
from invoices.normalize import normalize_name
from stock.services import create_stock_items, remember_pack_size

from .evaluate import _parse_date, draft_signature, evaluate_import
from .models import (
    CountImportStatus,
    CountUnitWord,
    StockCountImport,
    StockItemAlias,
    StockItemAliasKind,
)

DECISIONS = {"item", "new_item", "skip"}
logger = logging.getLogger(__name__)

MODES = {"add_together", "keep_last"}
NEEDS_ADD_ANYWAY = {"SAME_PHOTO", "POSSIBLE_DUPLICATE_SHEET"}
QUANTUM = Decimal("0.001")


class ImportNotReady(APIException):
    status_code = 409
    default_detail = "This sheet is not ready to be saved."
    default_code = "IMPORT_NOT_READY"


class ImportAlreadyConfirmed(APIException):
    status_code = 409
    default_detail = "This sheet has already been saved as a count."
    default_code = "IMPORT_ALREADY_CONFIRMED"


class AddAnywayRequired(APIException):
    status_code = 409
    default_detail = "This looks like a sheet you already saved. Add it anyway?"
    default_code = "ADD_ANYWAY_REQUIRED"

    def __init__(self, checks: list[dict]):
        super().__init__()
        self.extra = {"checks": checks}


@dataclass
class ConfirmResult:
    count: StockCount
    created: bool
    new_items: int
    lines_counted: int
    sheet_lines_skipped: int


def _row(line_id: str, field: str, message: str) -> dict:
    return {"row": 0, "line_id": line_id, "field": field, "message": message}


def _raw_by_line(raw_lines, line_ids: list[str]) -> dict[str, dict]:
    """Every sheet line exactly once, with one of item / new_item / skip."""
    if not isinstance(raw_lines, list):
        raise ValidationError({"lines": "Send a decision for every line of the sheet."})
    by_id: dict[str, dict] = {}
    errors = []
    for entry in raw_lines:
        line_id = entry.get("line_id") if isinstance(entry, dict) else None
        if line_id not in line_ids:
            errors.append(_row(str(line_id), "line_id", "This line is not part of the sheet."))
        elif line_id in by_id:
            errors.append(_row(line_id, "line_id", "This line is listed twice."))
        elif entry.get("decision") not in DECISIONS:
            errors.append(_row(line_id, "decision", "Choose item, new_item or skip."))
        else:
            by_id[line_id] = entry
    errors += [
        _row(i, "decision", "Choose what to do with this line.") for i in line_ids if i not in by_id
    ]
    if errors:
        raise CountValidationError(errors)
    return by_id


# counted_qty and pack_size_base_qty are DECIMAL(10, 3): Postgres refuses anything from 10 million up
# (SQLite does not, which is how this stayed hidden in tests). Say so on the line instead of a 500.
MAX_STORED = Decimal("9999999.999")


def _too_big(value) -> bool:
    try:
        return Decimal(str(value)) > MAX_STORED
    except ArithmeticError:
        return True


def _replay(business, key: str) -> StockCount | None:
    return StockCount.objects.filter(business=business, idempotency_key=key).first()


def locked_imports():
    """The import row, locked. Postgres refuses FOR UPDATE on the nullable side of the outer join that
    select_related("image") makes (SQLite has no row locks, so tests there never saw it): lock this
    table's row only."""
    return StockCountImport.objects.select_for_update(of=("self",)).select_related("image")


def confirm_import(business, user, import_id: int, body: dict) -> ConfirmResult:
    key = clean_idempotency_key(body.get("idempotency_key"))
    if key is None:
        raise ValidationError({"idempotency_key": "Send an idempotency key."})
    count_type = body.get("count_type")
    if count_type not in ("opening", "closing"):
        raise ValidationError({"count_type": "Choose opening or closing."})
    add_anyway = body.get("add_anyway") is True

    with transaction.atomic():
        imp = get_object_or_404(
            locked_imports(),
            id=import_id,
            business=business,
        )
        earlier = _replay(business, key)
        if earlier is not None:  # a retry of a request that already succeeded
            return ConfirmResult(earlier, False, 0, 0, 0)
        if imp.status == CountImportStatus.CONFIRMED:
            raise ImportAlreadyConfirmed()
        if imp.status != CountImportStatus.READY or not imp.draft:
            raise ImportNotReady()
        try:
            return _confirm(imp, business, user, body, key, count_type, add_anyway)
        except (DatabaseError, ArithmeticError, ValueError, KeyError, TypeError) as exc:
            # A line the checks above did not foresee. Log it with the traceback, then refuse the whole
            # sheet (nothing is saved: this block rolls back) with a plain reason, never a 500.
            logger.exception("count import %s confirm failed: %s", import_id, type(exc).__name__)
            raise CountValidationError(
                [
                    _row(
                        "",
                        "save",
                        "One of the lines could not be saved. Check the units and pack sizes, "
                        "or skip the lines you are unsure about.",
                    )
                ]
            ) from exc


def _confirm(imp, business, user, body, key, count_type, add_anyway) -> ConfirmResult:
    draft = imp.draft
    today = business_date_for(business)
    count_date = _parse_date(body.get("count_date"), "count_date") or _parse_date(
        draft.get("sheet_date"), "sheet_date"
    )
    count_date = count_date or today
    line_ids = [ln["line_id"] for ln in draft["lines"]]
    raw = _raw_by_line(body.get("lines"), line_ids)

    # The same function the owner's review used. A new_item from a Manager is a 403 in here, before
    # anything has been written.
    result = evaluate_import(
        imp,
        business,
        user,
        count_date=count_date,
        count_type=count_type,
        decisions=[raw[i] for i in line_ids],
        unit_words=body.get("unit_words"),
    )
    states = result["lines"]
    errors: list[dict] = []

    # Counted lines: decision item / new_item, whose unit state must be ok.
    counted = []  # (state, raw entry)
    new_names: dict[str, str] = {}
    for state in states:
        line_id = state["line_id"]
        entry = raw[line_id]
        if state["decision"] == "skip":
            continue
        if state.get("unit_state") != "ok":
            message = state.get("message") or {
                "needs_quantity": "Enter a quantity or skip this line.",
                "missing_unit": "Choose the unit this was counted in.",
                "unit_not_clear": "The unit is not clear: choose what it was counted in.",
            }.get(state.get("unit_state"), "Fix this line's quantity and unit first.")
            errors.append(_row(line_id, state.get("unit_state") or "unit", message))
            continue
        if "new_item_name_exists" in state["flags"]:
            errors.append(_row(line_id, "new_item", "You already have an item with this name."))
            continue
        pack = entry.get("pack_size_base_qty")
        if pack not in (None, ""):
            try:
                pack_ok = Decimal(str(pack)) > 0 and not _too_big(pack)
            except ArithmeticError:
                pack_ok = False
            if not pack_ok:
                errors.append(
                    _row(line_id, "pack_size", "Enter a pack size above 0 and under 10 million.")
                )
                continue
        if _too_big(state["base_quantity"]):
            errors.append(_row(line_id, "quantity", "That quantity is too large. Check it."))
            continue
        if state["decision"] == "new_item":
            name_key = normalize_name(state["new_item"]["name"])
            if name_key in new_names:
                errors.append(_row(line_id, "new_item", "Another line already adds this new item."))
                continue
            new_names[name_key] = line_id
        counted.append((state, entry))

    if not counted and not errors:
        errors.append(_row("", "lines", "Count at least one item before saving."))

    # listed twice: the same item on two or more counted lines needs one resolution.
    groups: dict[int, list] = {}
    for state, entry in counted:
        if state["decision"] == "item":
            groups.setdefault(state["resolved_stock_item_id"], []).append((state, entry))
    modes = {}
    for resolution in body.get("listed_twice") or []:
        if isinstance(resolution, dict) and resolution.get("mode") in MODES:
            modes[resolution.get("stock_item_id")] = resolution["mode"]
    # Several lines on one item are added together unless the owner chose to keep only the last one.
    for item_id, group in groups.items():
        if len(group) > 1:
            modes.setdefault(item_id, "add_together")

    items = {i.id: i for i in business.stock_items.filter(active=True)}
    for state, entry in counted:
        if "unusual_quantity" in state["flags"] and entry.get("confirm_unusual") is not True:
            errors.append(
                _row(
                    state["line_id"], "confirm_unusual", "This quantity looks unusual: confirm it."
                )
            )
    if errors:
        raise CountValidationError(errors)

    # Sheet-level checks.
    for check in result["checks"]:
        if check["code"] == "DATE_FUTURE":
            raise ValidationError({"count_date": "The count date can't be in the future."})
        if check["code"] == "COUNT_EXISTS":
            existing = StockCount.objects.get(id=check["data"]["count_id"])
            raise CountExists(existing, today=today)
    needs = [c for c in result["checks"] if c["code"] in NEEDS_ADD_ANYWAY]
    if needs and not add_anyway:
        raise AddAnywayRequired(needs)

    base_signature = draft_signature(draft)

    # ---- from here on, everything is written (the caller's transaction makes it all-or-nothing) ----
    new_specs = [(s, e) for s, e in counted if s["decision"] == "new_item"]
    created_by_line: dict[str, object] = {}
    if new_specs:
        rows = [
            {
                "name": s["new_item"]["name"],
                "unit": s["new_item"]["unit"],
                "low_stock_category": s["new_item"]["category"],
            }
            for s, _ in new_specs
        ]
        for (state, _), created in zip(
            new_specs, create_stock_items(business, rows, user), strict=True
        ):
            if not created.created:
                raise CountValidationError(
                    [_row(state["line_id"], "new_item", "You already have an item with this name.")]
                )
            created_by_line[state["line_id"]] = created.item
            log_action(
                user=user,
                action="stock_item.create",
                business=business,
                stock_item_id=created.item.id,
                source="count_import",
                import_id=imp.id,
            )

    def item_for(state):
        if state["decision"] == "new_item":
            return created_by_line[state["line_id"]]
        return items[state["resolved_stock_item_id"]]

    quantities: dict[int, Decimal] = {}
    confirm_ids: set[int] = set()
    for state, entry in counted:
        item = item_for(state)
        base = Decimal(state["base_quantity"])
        mode = modes.get(item.id)
        if item.id in quantities and mode == "add_together":
            quantities[item.id] += base
        else:  # a single line, or keep_last (the later line replaces the earlier)
            quantities[item.id] = base
        if entry.get("confirm_unusual") is True:
            confirm_ids.add(item.id)
    now = timezone.now()
    for quantity in quantities.values():
        if _too_big(quantity):
            raise CountValidationError(
                [_row("", "quantity", "The combined quantity for one item is too large. Check it.")]
            )
    for item_id, quantity in quantities.items():
        if item_id in confirm_ids:
            continue
        item = items.get(item_id)
        if item is not None and is_unusual(business, item, quantity.quantize(QUANTUM), now):
            raise CountValidationError(
                [
                    _row(
                        "",
                        "confirm_unusual",
                        f"The combined quantity of {item.name} looks unusual: confirm it.",
                    )
                ]
            )

    # Items not on the sheet (and sheet lines the owner skipped) are saved as skipped, never zero.
    new_item_ids = {i.id for i in created_by_line.values()}
    all_ids = set(items) | new_item_ids
    raw_lines = [
        {
            "stock_item": item_id,
            "state": CountLineState.COUNTED if item_id in quantities else CountLineState.SKIPPED,
            "counted_qty": str(quantities[item_id].quantize(QUANTUM))
            if item_id in quantities
            else None,
        }
        for item_id in sorted(all_ids)
    ]
    skipped_sheet_lines = sum(1 for s in states if s["decision"] == "skip")
    counted_result = create_count(
        business,
        user,
        count_type=count_type,
        raw_lines=raw_lines,
        confirm_ids=confirm_ids,
        count_date=count_date,
        idempotency_key=key,
        source=CountSource.IMPORTED,
        partly_saved=skipped_sheet_lines > 0,
    )
    count = counted_result.count
    if not counted_result.created:  # lost a race on the same key: the original stands
        return ConfirmResult(count, False, 0, 0, 0)

    # Pack sizes: only when the owner gave one. A different saved size changes only on request.
    for state, entry in counted:
        size = entry.get("pack_size_base_qty")
        try:
            decision_size = Decimal(str(size)) if size not in (None, "") else None
        except ArithmeticError:
            decision_size = None
        if decision_size is None or decision_size <= 0:
            continue
        item = item_for(state)
        if entry.get("remember_pack_size") is False:
            continue  # used for this count only
        if entry.get("update_pack_size") is True:
            item.pack_size_base_qty = decision_size
            item.save(update_fields=["pack_size_base_qty"])
        else:
            remember_pack_size(item, decision_size)

    # What the owner said "PC" (or any unit word) means on their sheets: pre-filled next time.
    for question in result["unit_questions"]:
        if question["answer"]:
            CountUnitWord.objects.update_or_create(
                business=business,
                word=question["word"],
                defaults={"unit": question["answer"]},
            )

    # Aliases the owner asked to remember.
    for state in states:
        entry = raw[state["line_id"]]
        if entry.get("remember") is not True:
            continue
        alias_key = normalize_name(state["name_as_written"])[:120]
        if not alias_key:
            continue
        if state["decision"] == "skip":
            kind, item = StockItemAliasKind.NOT_ITEM, None
        elif state["line_id"] in created_by_line or state["decision"] == "item":
            kind, item = StockItemAliasKind.ITEM, item_for(state)
        else:
            continue
        StockItemAlias.objects.update_or_create(
            business=business,
            normalized_alias=alias_key,
            defaults={"kind": kind, "stock_item": item, "created_by": user},
        )

    StoredImage.objects.filter(
        id__in=[i for i in [imp.image_id, *(imp.extra_image_ids or [])] if i],
        business=business,
        removed_at__isnull=True,
    ).update(attached=True)
    imp.status = CountImportStatus.CONFIRMED
    imp.confirmed_count = count
    imp.sheet_signature = base_signature
    imp.save(update_fields=["status", "confirmed_count", "sheet_signature"])
    log_action(
        user=user,
        action="stock_count_import.confirm",
        business=business,
        import_id=imp.id,
        count_id=count.id,
        new_items=len(created_by_line),
        lines_counted=len(quantities),
        sheet_lines_skipped=skipped_sheet_lines,
        add_anyway=add_anyway,
    )
    return ConfirmResult(count, True, len(created_by_line), len(quantities), skipped_sheet_lines)
