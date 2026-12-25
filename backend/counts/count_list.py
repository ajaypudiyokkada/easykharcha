"""C1 which items a count lists. On an ordinary day the opening and closing counts list the "daily"
items; on the business's weekly count day they list every item. Staff can switch to the full list on
any day. An item that is not on the list gets no count line at all (not skipped, not 0): its on hand
and its gap carry on from its last physical count."""

from stock.models import CountFrequency

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
SECONDS_PER_ITEM = 15
LIST_DAILY = "daily"
LIST_FULL = "full"


def is_weekly_day(business, business_date) -> bool:
    return business_date.weekday() == business.settings.weekly_count_day


def is_short_mode(business) -> bool:
    """True only when the owner chose the short daily list. Otherwise every item is counted."""
    return business.settings.count_mode == "short"


def default_list(business, business_date) -> str:
    if not is_short_mode(business) or is_weekly_day(business, business_date):
        return LIST_FULL
    return LIST_DAILY


def required_items(business, kind: str) -> dict:
    """The active items a count of this list kind must cover, by id."""
    items = business.stock_items.filter(active=True)
    # In full mode count_frequency is ignored: every item is on every count.
    if kind == LIST_DAILY and is_short_mode(business):
        items = items.filter(count_frequency=CountFrequency.DAILY)
    return {item.id: item for item in items}


def minutes_for(item_count: int) -> int:
    """About 15 seconds an item, at least a minute."""
    return max(1, round(item_count * SECONDS_PER_ITEM / 60))


def list_info(business, business_date, daily_count: int, full_count: int) -> dict:
    short = is_short_mode(business)
    return {
        "mode": "short" if short else "full",
        "weekly_day": is_weekly_day(business, business_date),
        "default": default_list(business, business_date),
        "daily_count": daily_count if short else full_count,
        "full_count": full_count,
        "weekly_day_label": WEEKDAYS[business.settings.weekly_count_day],
        "daily_minutes": minutes_for(daily_count if short else full_count),
        "full_minutes": minutes_for(full_count),
    }
