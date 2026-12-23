"""Fix a number: the owner, or the person who did the count, edits single lines of TODAY's opening or
closing count. The same unusual-value and big-drop checks run as when saving; each change is kept as
a CountLineEdit (old, new, who, when). Past days can't be edited."""

from decimal import Decimal

from django.db import transaction
from rest_framework.exceptions import PermissionDenied, ValidationError

from audit.log import log_action
from businesses.models import AccessRole
from stock.units import UnitEntryError, convert_entry_quantity

from .business_day import business_date_for
from .exceptions import CountValidationError, NeedsConfirmation
from .models import CountLine, CountLineEdit, CountLineState
from .service import (
    BIG_DROP_KEEPS,
    BIG_DROP_MIN_ITEMS,
    BIG_DROP_SHARE,
    is_unusual,
)

ZERO = Decimal("0")


def can_fix(business, user, count, access) -> bool:
    """The owner, or the person who did the count."""
    return (
        access is not None and access.role == AccessRole.OWNER
    ) or count.counted_by_id == user.id


def check_fixable(business, user, count, access):
    if not can_fix(business, user, count, access):
        raise PermissionDenied()
    if count.business_date != business_date_for(business):
        raise ValidationError({"detail": "Only today's counts can be fixed."})


def fix_lines(business, user, count, raw_lines, confirm_ids: set[int], now) -> int:
    """Apply the edits (one transaction). Returns how many lines changed."""
    if not isinstance(raw_lines, list) or not raw_lines:
        raise ValidationError({"lines": "Send the lines to fix."})
    lines = {line.stock_item_id: line for line in count.lines.select_related("stock_item").all()}
    errors: list[dict] = []
    edits: list[tuple[CountLine, Decimal]] = []
    for index, row in enumerate(raw_lines, start=1):
        item_id = row.get("stock_item") if isinstance(row, dict) else None
        line = lines.get(item_id)
        if line is None:
            errors.append(
                {"row": index, "field": "stock_item", "message": "That item is not in this count."}
            )
            continue
        try:
            typed = Decimal(str(row.get("counted_qty")))
        except Exception:
            errors.append({"row": index, "field": "counted_qty", "message": "Enter a number."})
            continue
        if typed < ZERO:
            errors.append({"row": index, "field": "counted_qty", "message": "Enter a number."})
            continue
        try:
            qty = convert_entry_quantity(typed, row.get("entry_unit") or None, line.stock_item)
        except UnitEntryError as exc:
            errors.append({"row": index, "field": "entry_unit", "message": str(exc)})
            continue
        if line.state == CountLineState.COUNTED and line.counted_qty == qty:
            continue  # nothing changed
        edits.append((line, qty))
    if errors:
        raise CountValidationError(errors)

    # The same checks as saving: unusually high values, and a line falling to (almost) nothing.
    flagged = [
        line.stock_item_id
        for line, qty in edits
        if line.stock_item_id not in confirm_ids and is_unusual(business, line.stock_item, qty, now)
    ]
    dropped = [
        line.stock_item_id
        for line, qty in edits
        if line.state == CountLineState.COUNTED
        and line.counted_qty is not None
        and line.counted_qty > ZERO
        and (qty == ZERO or qty < line.counted_qty * BIG_DROP_KEEPS)
    ]
    total = count.lines.count()
    if len(dropped) >= BIG_DROP_MIN_ITEMS or Decimal(len(dropped)) >= BIG_DROP_SHARE * total:
        drop_ids = [i for i in dropped if i not in confirm_ids]
    else:
        drop_ids = []
    needs = list(dict.fromkeys(flagged + drop_ids))
    if needs:
        raise NeedsConfirmation(needs, drop_ids)

    with transaction.atomic():
        for line, qty in edits:
            CountLineEdit.objects.create(
                line=line, old_qty=line.counted_qty, new_qty=qty, edited_by=user
            )
            line.counted_qty = qty
            line.state = CountLineState.COUNTED
            line.prefilled = False
            line.confirmed_unusual = line.stock_item_id in confirm_ids or line.confirmed_unusual
            line.save(update_fields=["counted_qty", "state", "prefilled", "confirmed_unusual"])
    if edits:
        log_action(
            user=user,
            action="count.fix",
            business=business,
            count_id=count.id,
            lines=[line.stock_item_id for line, _ in edits],
        )
    return len(edits)
