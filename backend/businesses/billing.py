"""Billing states, in one place. There is no payment gateway: our sales team collects payment and an
admin marks the business paid.

    trial / pending_payment --(plan_ends_at passes)--> grace --(7 days)--> read_only
    paid --(paid_until passes)--------------------------> grace --(7 days)--> read_only
    admin "Mark as paid" or "Extend trial" brings a business back.

Grace: everything works and a red banner shows. Read-only: the business can sign in and see everything,
but every write is refused with a 402 (businesses/middleware.py). Nothing is deleted.
`advance` runs on request (plan_def) and in the daily worker; it is safe to run twice."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

logger = logging.getLogger(__name__)

GRACE_DAYS = 7
BANNER_DAYS = 14  # the trial banner turns amber this many days before the end
MAX_EMAIL_ATTEMPTS = 3

TRIAL = "trial"
PENDING = "pending_payment"
PAID = "paid"
GRACE = "grace"
READ_ONLY = "read_only"

STATUS_LABELS = {
    TRIAL: "Trial · Pending payment",
    PENDING: "Pending payment",
    PAID: "Paid",
    GRACE: "Grace",
    READ_ONLY: "Read-only",
}


def read_only_message() -> str:
    from .plans import SALES_EMAIL

    return (
        "Your account is read-only until payment is completed. "
        f"Contact sales: WhatsApp +91 88674 64747 or {SALES_EMAIL}"
    )


def _tz(business) -> ZoneInfo:
    try:
        return ZoneInfo(business.timezone)
    except Exception:  # noqa: BLE001
        return ZoneInfo("Asia/Kolkata")


def period_end(business) -> datetime | None:
    """When the current trial or paid period ends (None = it doesn't)."""
    if business.billing_status in (TRIAL, PENDING):
        return business.plan_ends_at
    if business.billing_status == PAID and business.paid_until:
        # paid until the end of that day, in the business's own time zone
        day = business.paid_until + timedelta(days=1)
        return datetime(day.year, day.month, day.day, tzinfo=_tz(business))
    return None


def grace_ends_at(business) -> datetime | None:
    if business.billing_status in (GRACE, READ_ONLY) and business.period_ended_at:
        return business.period_ended_at + timedelta(days=GRACE_DAYS)
    return None


def is_read_only(business) -> bool:
    advance(business)
    return business.billing_status == READ_ONLY


def advance(business, *, now: datetime | None = None) -> bool:
    """Moves the business along the states when a date has passed. Returns True when it changed."""
    from .models import Business

    now = now or timezone.now()
    status = business.billing_status
    if status == READ_ONLY:
        return False
    if status == GRACE:
        ended = business.period_ended_at
        if ended is None or now < ended + timedelta(days=GRACE_DAYS):
            return False
        changed = Business.objects.filter(pk=business.pk, billing_status=GRACE).update(
            billing_status=READ_ONLY
        )
        if changed:
            business.billing_status = READ_ONLY
        return bool(changed)
    end = period_end(business)
    if end is None or end > now:
        return False
    new = READ_ONLY if now >= end + timedelta(days=GRACE_DAYS) else GRACE
    changed = Business.objects.filter(pk=business.pk, billing_status=status).update(
        billing_status=new, period_ended_at=end, is_trial=False
    )
    if not changed:
        return False
    business.billing_status = new
    business.period_ended_at = end
    business.is_trial = False
    queue_grace_email(business, new)
    return True


def mark_as_paid(business, *, plan: str, paid_until: date | None, note: str = "") -> None:
    """Sales has the money: the business is paid on `plan` until `paid_until` (None = no end)."""
    business.plan = plan
    business.billing_status = PAID
    business.is_trial = False
    business.paid_until = paid_until
    business.payment_note = note
    business.plan_ends_at = None
    business.period_ended_at = None
    business.save(
        update_fields=[
            "plan",
            "billing_status",
            "is_trial",
            "paid_until",
            "payment_note",
            "plan_ends_at",
            "period_ended_at",
        ]
    )


def extend_trial(business, *, days: int = 7, now: datetime | None = None) -> bool:
    """Adds days to a trial (also bringing back a business in grace or read-only if the new end is
    still ahead). False for a business that is paid."""
    now = now or timezone.now()
    if business.billing_status == PAID:
        return False
    base = business.plan_ends_at or business.period_ended_at or now
    new_end = base + timedelta(days=days)
    business.plan_ends_at = new_end
    if new_end > now:
        business.billing_status = TRIAL
        business.is_trial = True
        business.period_ended_at = None
    business.save(update_fields=["plan_ends_at", "billing_status", "is_trial", "period_ended_at"])
    return True


def billing_info(business, now: datetime | None = None) -> dict:
    """What the app shows: the state, the date it ends, days left and which banner to draw."""
    now = now or timezone.now()
    advance(business, now=now)
    status = business.billing_status
    end = period_end(business)
    days_left = None
    if end is not None:
        days_left = max(0, -(-int((end - now).total_seconds()) // 86400))
    banner = None
    if status == GRACE:
        banner = "grace"
    elif status == READ_ONLY:
        banner = "read_only"
    elif status in (TRIAL, PENDING) and days_left is not None and days_left <= BANNER_DAYS:
        banner = "trial_ending"
    grace_end = grace_ends_at(business)
    return {
        "status": status,
        "label": STATUS_LABELS.get(status, status),
        "pending_payment": status in (TRIAL, PENDING),
        "ends_at": end,
        "paid_until": business.paid_until,
        "days_left": days_left,
        "grace_ends_at": grace_end,
        "read_only": status == READ_ONLY,
        # What ended: a "trial", or a "paid" plan whose paid_until passed (the banner says so).
        "ended_kind": "paid" if business.paid_until else "trial",
        "banner": banner,
    }


# ---- email to sales (queued here, sent by the worker) --------------------------------------------


def admin_link(business) -> str:
    base = settings.ADMIN_BASE_URL.rstrip("/")
    path = settings.ADMIN_URL_PATH.strip("/")
    return f"{base}/{path}/businesses/business/{business.pk}/change/"


def queue_email(subject: str, body: str, to: str | None = None) -> None:
    from .models import OutboxEmail
    from .plans import SALES_EMAIL

    OutboxEmail.objects.create(to=to or SALES_EMAIL, subject=subject[:200], body=body)


def _owner_lines(business) -> list[str]:
    owner = business.created_by
    return [
        f"Restaurant: {business.name}",
        f"Owner: {owner.name}",
        f"Mobile: {owner.mobile}",
        f"City: {business.city or '-'}",
    ]


def queue_signup_email(business) -> None:
    ends = business.plan_ends_at.astimezone(_tz(business)).strftime("%d %b %Y")
    interest = business.plan_interest.capitalize() if business.plan_interest else "-"
    body = "\n".join(
        [
            *_owner_lines(business),
            "Plan: Growth (3-month trial, pending payment)",
            f"Trial ends: {ends}",
            f"Asked about: {interest}",
            f"Admin: {admin_link(business)}",
        ]
    )
    queue_email(f"New signup: {business.name}", body)


def queue_grace_email(business, new_status: str) -> None:
    ended = business.period_ended_at.astimezone(_tz(business)).strftime("%d %b %Y")
    state = "read-only" if new_status == READ_ONLY else "grace (7 days)"
    body = "\n".join(
        [
            *_owner_lines(business),
            f"Plan: {business.plan.capitalize()}",
            f"Period ended: {ended}",
            f"Now: {state}. Payment not recorded yet.",
            f"Admin: {admin_link(business)}",
        ]
    )
    queue_email(f"Payment due ({state}): {business.name}", body)


def email_configured() -> bool:
    return bool(settings.EMAIL_HOST)


def send_outbox(batch: int = 10) -> int:
    """The worker's job: sends queued emails. Without an email server it logs them and marks them
    skipped; a failure is retried a few times and never raises."""
    from .models import OutboxEmail

    rows = list(OutboxEmail.objects.filter(status="queued")[:batch])
    for row in rows:
        if not email_configured():
            logger.info("Email not configured; skipped: %s | %s", row.subject, row.body)
            OutboxEmail.objects.filter(pk=row.pk).update(status="skipped")
            continue
        try:
            send_mail(row.subject, row.body, settings.DEFAULT_FROM_EMAIL, [row.to])
        except Exception as error:  # noqa: BLE001 - email must never stop the worker
            attempts = row.attempts + 1
            OutboxEmail.objects.filter(pk=row.pk).update(
                attempts=attempts,
                error=f"{type(error).__name__}"[:300],
                status="failed" if attempts >= MAX_EMAIL_ATTEMPTS else "queued",
            )
            logger.warning("Could not send the email %r (attempt %s)", row.subject, attempts)
        else:
            OutboxEmail.objects.filter(pk=row.pk).update(status="sent", sent_at=timezone.now())
    return len(rows)


def run_billing_cycle(now: datetime | None = None) -> int:
    """The daily job: advance every business whose period has an end. Returns how many moved."""
    from .models import Business

    moved = 0
    for business in Business.objects.filter(billing_status__in=[TRIAL, PENDING, PAID, GRACE]):
        if advance(business, now=now):
            moved += 1
    return moved
