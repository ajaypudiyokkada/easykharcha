"""Step SC-1: the one place a stock count is created, shared by the manual count endpoint
(counts/views.py) and, later, the import-a-sheet confirm. Everything the old endpoint did stays the
same; what is new is an optional count date, an optional idempotency key, the `source`/`partly_saved`
fields, and a clear COUNT_EXISTS error instead of a bare duplicate."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from audit.log import log_action
from businesses.models import Business
from purchases.models import PurchaseLine
from stock.units import UnitEntryError, convert_entry_quantity

from .business_day import business_date_for, has_any_count
from .config import (
    ABSOLUTE_LIMIT_BASE_QTY,
    UNUSUAL_VALUE_LOOKBACK_COUNTS,
    UNUSUAL_VALUE_LOOKBACK_DAYS,
    UNUSUAL_VALUE_MULTIPLIER,
)
from .count_list import LIST_DAILY, LIST_FULL, required_items
from .exceptions import (
    ClosingEarly,
    CountExists,
    CountValidationError,
    NeedsConfirmation,
    OpeningRequired,
)
from .gap import ZERO
from .models import CountLine, CountLineState, CountSource, CountType, StockCount
from .prefill import count_prefill, matches_prefill
from .serializers import CountLineRowSerializer
from .today_status import deadline_at_for, opening_skipped

# A count dated further back than this is allowed but flagged (`date_is_old`) so the screen can ask
# the owner to check the date.
OLD_COUNT_DAYS = 7


@dataclass
class CountResult:
    count: StockCount
    created: bool  # False = a replay of the same idempotency key
    date_is_old: bool


def _row_errors_from(row_number: int, errors: dict) -> list[dict]:
    flattened = []
    for field, messages in errors.items():
        message = messages[0] if isinstance(messages, list) else messages
        flattened.append({"row": row_number, "field": field, "message": str(message)})
    return flattened


def exceeds_absolute_limit(stock_item, base_qty: Decimal | None) -> bool:
    """Step 77: True when a base-unit quantity is over the fixed limit for the item's unit family
    (weight 500 kg, volume 500 L, pieces 5000). Pure — no history needed, so the import review can
    call it for a line before anything is saved."""
    if base_qty is None:
        return False
    limit = ABSOLUTE_LIMIT_BASE_QTY.get(stock_item.unit_family)
    return limit is not None and base_qty > limit


def is_unusual(business: Business, stock_item, counted_qty: Decimal | None, now) -> bool:
    """The guard rule from counts/config.py: a value over the fixed limit for its unit family, or more
    than 3x the higher of the item's own recent-count history or how much was bought recently — the
    3x rule only once there's an earlier count to compare against, and skipped when that earlier count
    was 0 (restocking from empty is normal). Never for zero or blank."""
    if counted_qty is None or counted_qty == 0:
        return False
    if exceeds_absolute_limit(stock_item, counted_qty):
        return True
    recent_counted = list(
        CountLine.objects.filter(
            stock_item=stock_item,
            count__business=business,
            state=CountLineState.COUNTED,
            counted_qty__isnull=False,
        )
        .order_by("-count__submitted_at")[:UNUSUAL_VALUE_LOOKBACK_COUNTS]
        .values_list("counted_qty", flat=True)
    )
    if not recent_counted or recent_counted[0] == 0:
        return False
    highest_recent = max(recent_counted)
    since = now - timedelta(days=UNUSUAL_VALUE_LOOKBACK_DAYS)
    bought_recently = (
        PurchaseLine.objects.filter(
            stock_item=stock_item,
            purchase__business=business,
            purchase__is_deleted=False,
            purchase__purchase_date_time__gte=since,
        ).aggregate(total=Sum("quantity"))["total"]
        or ZERO
    )
    threshold = max(highest_recent, bought_recently)
    return counted_qty > UNUSUAL_VALUE_MULTIPLIER * threshold


BIG_DROP_MIN_ITEMS = 5  # this many items falling to (almost) nothing...
BIG_DROP_SHARE = Decimal("0.2")  # ...or this share of the items in the count
BIG_DROP_KEEPS = Decimal("0.2")  # "almost nothing": less than 20% of the pre-filled value left


def big_drop_ids(cleaned, prefill) -> list[int]:
    """Items that went from a pre-filled value above 0 to 0, or lost more than 80% of it — only when
    that happens to 5 or more items, or to 20% of the items in the count. Items whose pre-fill was 0
    (or blank) never count. Separate from is_unusual, which never flags 0 by design."""
    if prefill is None or not cleaned:
        return []
    drops = []
    for data in cleaned:
        qty = data.get("counted_qty")
        row = prefill.rows.get(data["stock_item"].id)
        if data["state"] != CountLineState.COUNTED or qty is None:
            continue
        if row is None or row.quantity is None or row.quantity <= 0:
            continue
        if qty == 0 or qty < row.quantity * BIG_DROP_KEEPS:
            drops.append(data["stock_item"].id)
    if len(drops) >= BIG_DROP_MIN_ITEMS or Decimal(len(drops)) >= BIG_DROP_SHARE * len(cleaned):
        return drops
    return []


def _clock_text(moment, tz) -> str:
    """ "6:28 pm": a time of day in the business's own time zone."""
    local = timezone.localtime(moment, tz)
    hour = local.hour % 12 or 12
    return f"{hour}:{local.minute:02d} {'am' if local.hour < 12 else 'pm'}"


def count_date_is_old(business: Business, count: StockCount) -> bool:
    """True when the count's date is more than OLD_COUNT_DAYS before the day it was recorded."""
    recorded_on = business_date_for(business, count.submitted_at)
    return (recorded_on - count.business_date).days > OLD_COUNT_DAYS


def clean_idempotency_key(raw) -> str | None:
    key = str(raw or "").strip()[:64]
    return key or None


def create_count(
    business: Business,
    user,
    *,
    count_type: str,
    raw_lines,
    confirm_ids: set[int] | None = None,
    count_date: date | None = None,
    idempotency_key: str | None = None,
    source: str = CountSource.MANUAL,
    partly_saved: bool = False,
    close_early: bool = False,
    count_list: str = LIST_FULL,
) -> CountResult:
    confirm_ids = confirm_ids or set()
    now = timezone.now()
    today = business_date_for(business, now)

    # A replay of a request that already succeeded: hand back the original, change nothing.
    if idempotency_key:
        earlier = StockCount.objects.filter(
            business=business, idempotency_key=idempotency_key
        ).first()
        if earlier is not None:
            return CountResult(earlier, False, count_date_is_old(business, earlier))

    business_date = count_date or today
    if business_date > today:
        raise ValidationError({"count_date": "The count date can't be in the future."})
    is_today = business_date == today

    is_first_count = not has_any_count(business)
    existing = StockCount.objects.filter(
        business=business, count_type=count_type, business_date=business_date
    ).first()
    if existing is not None:
        raise CountExists(existing, today=today)

    missing_opening = False
    if count_type == CountType.CLOSING:
        opening_done = StockCount.objects.filter(
            business=business, count_type=CountType.OPENING, business_date=business_date
        ).exists()
        if not opening_done:
            # No closing count without the opening, unless the owner skipped it for today.
            if not opening_skipped(business, business_date):
                raise OpeningRequired()
            missing_opening = True

    # A closing count before its time asks first ("Are you closing for the day?"). The very first count
    # and an imported sheet are never early.
    if (
        count_type == CountType.CLOSING
        and is_today
        and not is_first_count
        and source != CountSource.IMPORTED
        and not close_early
    ):
        due_from = deadline_at_for(business, business_date, CountType.CLOSING)
        if now < due_from:
            tz = ZoneInfo(business.timezone)
            raise ClosingEarly(_clock_text(now, tz), _clock_text(due_from, tz))

    if not isinstance(raw_lines, list) or not raw_lines:
        raise ValidationError({"lines": "Count or skip every item before saving."})

    if count_list not in (LIST_DAILY, LIST_FULL):
        raise ValidationError({"list": "Choose the daily or the full list."})
    # The items this count has to cover: the daily list, or every item. Items that are not on the list
    # get no line at all.
    active_items = required_items(business, count_list)

    row_errors: list[dict] = []
    cleaned = []
    seen_ids: set[int] = set()
    for index, row in enumerate(raw_lines, start=1):
        serializer = CountLineRowSerializer(data=row)
        if not serializer.is_valid():
            row_errors.extend(_row_errors_from(index, serializer.errors))
            continue
        data = serializer.validated_data
        item = active_items.get(data["stock_item"])
        if item is None:
            row_errors.append(
                {
                    "row": index,
                    "field": "stock_item",
                    "message": "Choose a stock item from this business.",
                }
            )
            continue
        if item.id in seen_ids:
            row_errors.append(
                {"row": index, "field": "stock_item", "message": "Already listed in this count."}
            )
            continue
        seen_ids.add(item.id)
        data["stock_item"] = item
        entry_unit = data.pop("entry_unit", None)
        if data["counted_qty"] is not None:
            try:
                data["counted_qty"] = convert_entry_quantity(data["counted_qty"], entry_unit, item)
            except UnitEntryError as exc:
                row_errors.append({"row": index, "field": "entry_unit", "message": str(exc)})
                continue
        cleaned.append(data)

    if seen_ids != set(active_items):
        row_errors.append(
            {
                "row": 0,
                "field": "lines",
                "message": "Every item on the list must be counted or skipped.",
            }
        )

    if row_errors:
        raise CountValidationError(row_errors)

    # Every manual count form starts from the previous count: a line still at that value is not
    # "unusual", and is saved as prefilled. (An imported sheet is its own source: unchanged.)
    prefill = (
        count_prefill(business, count_type, business_date, [d["stock_item"].id for d in cleaned])
        if source == CountSource.MANUAL
        else None
    )
    needs_confirmation_ids = [
        data["stock_item"].id
        for data in cleaned
        if data["stock_item"].id not in confirm_ids
        and not matches_prefill(prefill, data["stock_item"].id, data.get("counted_qty"))
        and is_unusual(business, data["stock_item"], data.get("counted_qty"), now)
    ]
    # A separate rule: many items falling to (almost) nothing at once looks like a skipped count.
    drops = [] if is_first_count else big_drop_ids(cleaned, prefill)
    drop_ids = [i for i in drops if i not in confirm_ids]
    flagged = list(dict.fromkeys(needs_confirmation_ids + drop_ids))
    if flagged:
        raise NeedsConfirmation(flagged, drop_ids)

    deadline_at = deadline_at_for(business, business_date, count_type)
    # Step 23d: a business's first-ever count is allowed at any time of day — never late. A count
    # for an earlier date (an import of an old sheet) is never "late" either: lateness is about
    # today's deadline.
    is_late = is_today and now > deadline_at and not is_first_count
    minutes_late = int((now - deadline_at).total_seconds() // 60) if is_late else 0

    try:
        with transaction.atomic():
            count = StockCount.objects.create(
                business=business,
                count_type=count_type,
                business_date=business_date,
                counted_by=user,
                deadline_at=deadline_at,
                is_late=is_late,
                minutes_late=minutes_late,
                missing_opening=missing_opening,
                source=source,
                partly_saved=partly_saved,
                idempotency_key=idempotency_key,
            )
            CountLine.objects.bulk_create(
                [
                    CountLine(
                        count=count,
                        stock_item=data["stock_item"],
                        counted_qty=data["counted_qty"],
                        state=data["state"],
                        confirmed_unusual=data["stock_item"].id in confirm_ids,
                        # Only a row really still at its starting value is "prefilled".
                        prefilled=bool(
                            data.get("prefilled")
                            and data["state"] == CountLineState.COUNTED
                            and matches_prefill(
                                prefill, data["stock_item"].id, data.get("counted_qty")
                            )
                        ),
                    )
                    for data in cleaned
                ]
            )
    except IntegrityError:
        # Two requests raced: either the same idempotency key or the same type+date landed first.
        if idempotency_key:
            earlier = StockCount.objects.filter(
                business=business, idempotency_key=idempotency_key
            ).first()
            if earlier is not None:
                return CountResult(earlier, False, count_date_is_old(business, earlier))
        existing = StockCount.objects.filter(
            business=business, count_type=count_type, business_date=business_date
        ).first()
        if existing is not None:
            raise CountExists(existing, today=today) from None
        raise

    date_is_old = (today - business_date).days > OLD_COUNT_DAYS
    log_action(
        user=user,
        action="count.create",
        business=business,
        count_id=count.id,
        count_type=count_type,
        business_date=str(business_date),
        source=source,
        count_date=str(business_date),
        date_is_old=date_is_old,
        is_late=is_late,
        minutes_late=minutes_late,
        missing_opening=missing_opening,
        items_counted=sum(1 for d in cleaned if d["state"] == CountLineState.COUNTED),
        items_skipped=sum(1 for d in cleaned if d["state"] == CountLineState.SKIPPED),
        items_not_sure=sum(1 for d in cleaned if d["state"] == CountLineState.NOT_SURE),
    )
    return CountResult(count, True, date_is_old)
