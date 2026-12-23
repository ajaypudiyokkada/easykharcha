"""Plans and limits, in one place (Pricing step 1). Three plans: FREE, GROWTH, PRO. A business has a
plan, a price tier (launch or regular), and optionally an end date: a trial ends there and the
business drops to FREE. There is no payment yet; an admin sets the plan by hand.

Everything a plan allows is in PLANS below; the rest of the code asks `plan_def(business)`. Billing,
GST invoices, printing, the one-tap WhatsApp share, purchases, counts and wastage are on every plan
and are never gated here."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import APIException

TRIAL_MONTHS = 3
SALES_WHATSAPP = "918867464747"


class PlanKey:
    FREE = "free"
    GROWTH = "growth"
    PRO = "pro"

    CHOICES = [("free", "Free"), ("growth", "Growth"), ("pro", "Pro")]


class PriceTier:
    LAUNCH = "launch"
    REGULAR = "regular"

    CHOICES = [("launch", "Launch"), ("regular", "Regular")]


@dataclass(frozen=True)
class PlanDef:
    key: str
    label: str
    # (monthly, yearly) in rupees.
    launch: tuple[int, int]
    regular: tuple[int, int]
    report_days: int | None  # None = full reports
    team_members: int | None  # people besides the Owner; None = unlimited
    ai_photos: int  # per calendar month
    alerts: bool
    recipe_dishes: int | None  # dishes that may have a recipe; None = unlimited
    whatsapp_bills: int  # automatic WhatsApp bills per calendar month
    kitchen: bool  # Kitchen tokens, Floor, tables, open orders


PLANS: dict[str, PlanDef] = {
    PlanKey.FREE: PlanDef(
        key=PlanKey.FREE,
        label="Free",
        launch=(0, 0),
        regular=(0, 0),
        report_days=7,
        team_members=2,
        ai_photos=0,
        alerts=False,
        recipe_dishes=10,
        whatsapp_bills=0,
        kitchen=False,
    ),
    PlanKey.GROWTH: PlanDef(
        key=PlanKey.GROWTH,
        label="Growth",
        launch=(500, 4999),
        regular=(799, 7999),
        report_days=None,
        team_members=10,
        ai_photos=60,
        alerts=True,
        recipe_dishes=None,
        whatsapp_bills=500,
        kitchen=True,
    ),
    PlanKey.PRO: PlanDef(
        key=PlanKey.PRO,
        label="Pro",
        launch=(1000, 9999),
        regular=(1499, 14999),
        report_days=None,
        team_members=None,
        ai_photos=200,
        alerts=True,
        recipe_dishes=None,
        whatsapp_bills=2500,
        kitchen=True,
    ),
}


class PlanLimitReached(APIException):
    """A plan limit or a feature the plan doesn't include. Blocks only that action."""

    status_code = 403
    default_code = "PLAN_LIMIT"
    default_detail = "This isn't available on your plan."


def add_months(moment: datetime, months: int) -> datetime:
    index = moment.month - 1 + months
    year, month = moment.year + index // 12, index % 12 + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


def start_trial(business, *, now: datetime | None = None, plan: str = PlanKey.GROWTH) -> None:
    """The launch offer: a new signup gets GROWTH free for three months at the launch price.
    Saves the business."""
    now = now or timezone.now()
    business.plan = plan
    business.price_tier = PriceTier.LAUNCH
    business.is_trial = True
    business.plan_started_at = now
    business.plan_ends_at = add_months(now, TRIAL_MONTHS)
    business.save(
        update_fields=["plan", "price_tier", "is_trial", "plan_started_at", "plan_ends_at"]
    )


def expire_if_due(business, *, now: datetime | None = None) -> bool:
    """When the end date has passed, the business moves to FREE (any plan with an end date, trial
    or not). Checked on request and by `manage.py expire_trials`. Returns True when it changed."""
    now = now or timezone.now()
    if business.plan_ends_at is None or business.plan_ends_at > now:
        return False
    if business.plan == PlanKey.FREE and not business.is_trial:
        return False
    business.plan = PlanKey.FREE
    business.is_trial = False
    business.plan_started_at = business.plan_ends_at
    business.plan_ends_at = None
    business.save(update_fields=["plan", "is_trial", "plan_started_at", "plan_ends_at"])
    return True


def plan_def(business) -> PlanDef:
    expire_if_due(business)
    return PLANS.get(business.plan, PLANS[PlanKey.FREE])


def _tz(business) -> ZoneInfo:
    try:
        return ZoneInfo(business.timezone)
    except Exception:  # noqa: BLE001 - an unknown zone name falls back to India time
        return ZoneInfo("Asia/Kolkata")


def month_start(business, now: datetime | None = None) -> date:
    local = (now or timezone.now()).astimezone(_tz(business))
    return local.date().replace(day=1)


def next_month_label(business, now: datetime | None = None) -> str:
    first = month_start(business, now)
    nxt = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    return f"{nxt.day} {nxt.strftime('%b')}"


def usage_row(business, now: datetime | None = None):
    from .models import BusinessUsage

    row, _ = BusinessUsage.objects.get_or_create(
        business=business, month=month_start(business, now)
    )
    return row


def _upgrade_hint(plan: PlanDef) -> str:
    return "Talk to us to add more." if plan.key == PlanKey.PRO else "Upgrade to Pro"


def needs_plan(plan: PlanDef, feature: str) -> str:
    """The plan a feature first appears on, for the 'Available on ...' note."""
    return "Growth"


def require_feature(business, feature: str, what: str) -> PlanDef:
    """`feature` is a boolean field of PlanDef (alerts, kitchen). Raises PlanLimitReached."""
    plan = plan_def(business)
    if not getattr(plan, feature):
        raise PlanLimitReached(f"{what} is available on Growth.")
    return plan


def consume_ai_photos(business, count: int = 1) -> None:
    """Counts `count` photo readings against this month's limit, or raises PlanLimitReached."""
    if count <= 0:
        return
    plan = plan_def(business)
    if plan.ai_photos <= 0:
        raise PlanLimitReached("Reading photos with AI is available on Growth.")
    with transaction.atomic():
        row = usage_row(business)
        from .models import BusinessUsage

        row = BusinessUsage.objects.select_for_update().get(pk=row.pk)
        if row.ai_photos_used + count > plan.ai_photos:
            hint = _upgrade_hint(plan)
            raise PlanLimitReached(
                f"You've used this month's {plan.ai_photos} photo readings. "
                f"{hint} or wait until {next_month_label(business)}."
            )
        BusinessUsage.objects.filter(pk=row.pk).update(ai_photos_used=F("ai_photos_used") + count)


def refund_ai_photos(business, count: int = 1) -> None:
    """Gives back photo readings when the read was refused before any AI call was made."""
    from .models import BusinessUsage

    row = usage_row(business)
    BusinessUsage.objects.filter(pk=row.pk, ai_photos_used__gte=count).update(
        ai_photos_used=F("ai_photos_used") - count
    )


def whatsapp_bill_limit(business) -> int:
    """How many automatic WhatsApp bills this business may send a month. Growth and Pro have their own
    limit; an admin override on another plan uses the Growth limit; otherwise 0 (not available)."""
    limit = plan_def(business).whatsapp_bills
    if limit <= 0 and getattr(business, "whatsapp_override", False):
        return PLANS[PlanKey.GROWTH].whatsapp_bills
    return limit


def consume_whatsapp_bill(business) -> bool:
    """Counts one automatic WhatsApp bill against this month's limit. False (and nothing counted)
    when the limit is used up or the feature isn't available."""
    from .models import BusinessUsage

    limit = whatsapp_bill_limit(business)
    if limit <= 0:
        return False
    with transaction.atomic():
        row = usage_row(business)
        row = BusinessUsage.objects.select_for_update().get(pk=row.pk)
        if row.whatsapp_bills_sent >= limit:
            return False
        BusinessUsage.objects.filter(pk=row.pk).update(
            whatsapp_bills_sent=F("whatsapp_bills_sent") + 1
        )
    return True


def refund_whatsapp_bill(business) -> None:
    """Gives one automatic WhatsApp bill back when a counted send did not go out."""
    from .models import BusinessUsage

    row = usage_row(business)
    BusinessUsage.objects.filter(pk=row.pk, whatsapp_bills_sent__gte=1).update(
        whatsapp_bills_sent=F("whatsapp_bills_sent") - 1
    )


def plan_summary(business) -> dict:
    """What the app needs to show 'Your plan' and to hide or note locked features."""
    plan = plan_def(business)
    row = usage_row(business)
    prices = plan.launch if business.price_tier == PriceTier.LAUNCH else plan.regular
    return {
        "plan": plan.key,
        "label": plan.label,
        "price_tier": business.price_tier,
        "monthly_price": prices[0],
        "yearly_price": prices[1],
        "is_trial": business.is_trial,
        "started_at": business.plan_started_at,
        "ends_at": business.plan_ends_at,
        "limits": {
            "report_days": plan.report_days,
            "team_members": plan.team_members,
            "ai_photos": plan.ai_photos,
            "alerts": plan.alerts,
            "recipe_dishes": plan.recipe_dishes,
            "whatsapp_bills": plan.whatsapp_bills,
            "kitchen": plan.kitchen,
        },
        "usage": {
            "ai_photos_used": row.ai_photos_used,
            "whatsapp_bills_sent": row.whatsapp_bills_sent,
            "resets_on": next_month_label(business),
        },
        "contact_whatsapp": SALES_WHATSAPP,
    }


def check_recipe_room(business) -> None:
    """A new recipe needs room under the plan's dish limit (FREE: 10 dishes with a recipe). Recipes
    already saved stay visible and editable after a downgrade; only adding another is blocked."""
    limit = plan_def(business).recipe_dishes
    if limit is None:
        return
    from stock.models import RecipeStatus

    have = business.sell_items.filter(recipe_status=RecipeStatus.CONFIRMED).count()
    if have >= limit:
        raise PlanLimitReached(
            f"Your plan includes recipes for {limit} dishes. Upgrade to add more."
        )
