"""C4 spot checks: a few items counted blind in the middle of the day, as an honest check on the numbers.

When one is due: spot checks are on, today's opening is done (or skipped), the closing count is not
done and its time has not come, and a sale has been rung up today. The first is due a random while (10
to 120 minutes, the same for the same day) after the first sale; a later one the same way after the
previous. It expires at closing time. EK picks the items: weighted towards what is worth most, what had
a gap in the last closing, and what has gone longest without a physical count; from the daily list
first; never the same items two checks in a row."""

import random
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db.models import OuterRef, Q, Subquery
from django.utils import timezone

from sales.models import Sale, SaleSource
from stock.count_lists import item_values
from stock.models import CountFrequency

from .models import CountLine, CountLineState, CountType, SpotCheck, StockCount
from .today_status import deadline_at_for, status_for

ZERO = Decimal("0")
MIN_DELAY_MINUTES = 10
MAX_DELAY_MINUTES = 120
AGE_CAP_DAYS = 14


def _rng(business, business_date, number, salt="items") -> random.Random:
    return random.Random(f"{business.id}:{business_date}:{number}:{salt}")


def delay_minutes(business, business_date, number) -> int:
    return _rng(business, business_date, number, "when").randint(
        MIN_DELAY_MINUTES, MAX_DELAY_MINUTES
    )


def _days_since_counted(business, items, now) -> dict[int, int | None]:
    latest = CountLine.objects.filter(
        stock_item=OuterRef("pk"), state=CountLineState.COUNTED, counted_qty__isnull=False
    ).order_by("-count__submitted_at", "-id")
    from stock.models import StockItem

    rows = (
        StockItem.objects.filter(id__in=[i.id for i in items])
        .annotate(at=Subquery(latest.values("count__submitted_at")[:1]))
        .values_list("id", "at")
    )
    return {item_id: ((now - at).days if at else None) for item_id, at in rows}


def _gap_ids(business) -> set[int]:
    from .gap import lines_with_gap

    closing = (
        StockCount.objects.filter(business=business, count_type=CountType.CLOSING)
        .order_by("-business_date", "-submitted_at")
        .first()
    )
    if closing is None:
        return set()
    return {line["stock_item"] for line in lines_with_gap(business, closing) if line["flagged"]}


def weights_for(business, items, now) -> dict[int, float]:
    """Pick weights: every item has a base chance; value, past gaps and time since a count add more."""
    values = item_values(business, items)
    top = max(values.values(), default=ZERO)
    ages = _days_since_counted(business, items, now)
    flagged = _gap_ids(business)
    weights = {}
    for item in items:
        value_part = float(values[item.id] / top) if top > ZERO else 0.0
        age = ages.get(item.id)
        age_part = 1.0 if age is None else min(age, AGE_CAP_DAYS) / AGE_CAP_DAYS
        weights[item.id] = (
            1.0 + 3.0 * value_part + 3.0 * age_part + (2.0 if item.id in flagged else 0.0)
        )
    return weights


def pick_items(
    business, business_date, number, *, count=None, rng=None, now=None, weights=None
) -> list[int]:
    """The ids for check `number` of the day. Deterministic for the same day and number (or the given
    `rng`)."""
    now = now or timezone.now()
    count = count or business.settings.spot_check_items
    rng = rng or _rng(business, business_date, number)
    items = [
        i for i in business.stock_items.filter(active=True).order_by("id") if not i.is_consumable
    ]
    previous = (
        SpotCheck.objects.filter(business=business)
        .exclude(business_date=business_date, number__gte=number)
        .order_by("-business_date", "-number")
        .first()
    )
    avoid = set(previous.item_ids) if previous else set()
    # Full mode ignores the daily list: every item can be picked.
    if business.settings.count_mode == "short":
        daily = [i for i in items if i.count_frequency == CountFrequency.DAILY]
    else:
        daily = list(items)
    weights = weights if weights is not None else weights_for(business, items, now)

    def pool(candidates):
        return [i for i in candidates if i.id not in avoid]

    # The daily list first; the rest only when the daily list cannot fill the check. Never an item
    # from the previous check unless there is nothing else.
    chosen_pool = pool(daily)
    if len(chosen_pool) < count:
        chosen_pool += [i for i in pool(items) if i not in chosen_pool]
    if len(chosen_pool) < count:
        chosen_pool += [i for i in items if i not in chosen_pool]
    picked: list[int] = []
    candidates = list(chosen_pool)
    while candidates and len(picked) < count:
        total = sum(weights[i.id] for i in candidates)
        mark = rng.random() * total
        running = 0.0
        for index, item in enumerate(candidates):
            running += weights[item.id]
            if mark <= running:
                picked.append(item.id)
                candidates.pop(index)
                break
    return picked


def current_check(business, now=None) -> SpotCheck | None:
    """Today's spot check that is due now and not done, creating it the first time it is asked for."""
    settings = business.settings
    if not settings.spot_checks_enabled:
        return None
    now = now or timezone.now()
    status = status_for(business, now)
    business_date = status["business_date"]
    opening_ok = status["opening"]["state"] in ("done", "skipped")
    expires_at = deadline_at_for(business, business_date, CountType.CLOSING)
    if not opening_ok or status["closing"]["state"] == "done" or now >= expires_at:
        return None

    todays = list(SpotCheck.objects.filter(business=business, business_date=business_date))
    open_check = next((c for c in todays if c.count_id is None and c.expires_at > now), None)
    if open_check is not None:
        return open_check
    number = len(todays) + 1
    if number > settings.spot_checks_per_day:
        return None
    # The first sale of THIS business day. A bill rung up before the day began (2 am on a day that
    # starts at 5 am) belongs to the day before. A manual entry is dated by the date typed on it.
    day_start = datetime.combine(
        business_date, time(hour=settings.day_starts_hour), tzinfo=ZoneInfo(business.timezone)
    )
    anchor = (
        Sale.objects.filter(business=business, business_date__gte=business_date, is_deleted=False)
        .filter(Q(source=SaleSource.MANUAL) | Q(created_at__gte=day_start))
        .order_by("created_at")
        .values_list("created_at", flat=True)
        .first()
    )
    done_times = [c.count.submitted_at for c in todays if c.count_id is not None]
    if done_times:
        anchor = max(done_times)
    if anchor is None:
        return None  # nothing sold yet today
    if now < anchor + timedelta(minutes=delay_minutes(business, business_date, number)):
        return None
    ids = pick_items(business, business_date, number, now=now)
    if not ids:
        return None
    return SpotCheck.objects.create(
        business=business,
        business_date=business_date,
        number=number,
        item_ids=ids,
        expires_at=expires_at,
    )
