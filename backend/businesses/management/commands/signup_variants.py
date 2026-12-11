"""Read-only: how many businesses signed up per landing A/B variant in a date range.
Used by deploy/ab_report.sh. Run: python manage.py signup_variants --from 2026-12-01 --to 2026-12-31
(both dates inclusive, in the business time zone's calendar day of the server clock)."""

from datetime import date, datetime, time, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count
from django.utils import timezone

from businesses.models import Business


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise CommandError(f"'{text}' is not a date (use YYYY-MM-DD).") from exc


class Command(BaseCommand):
    help = "Print businesses signed up per landing variant (a, b, none) between two dates."

    def add_arguments(self, parser):
        parser.add_argument("--from", dest="start", required=True, help="First day, YYYY-MM-DD")
        parser.add_argument("--to", dest="end", required=True, help="Last day, YYYY-MM-DD")

    def handle(self, *args, **options):
        start, end = _day(options["start"]), _day(options["end"])
        if end < start:
            raise CommandError("--to is before --from.")
        tz = timezone.get_current_timezone()
        lower = timezone.make_aware(datetime.combine(start, time.min), tz)
        upper = timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min), tz)
        rows = (
            Business.objects.filter(created_at__gte=lower, created_at__lt=upper)
            .values("signup_variant")
            .annotate(n=Count("id"))
        )
        counts = {row["signup_variant"]: row["n"] for row in rows}
        for key, label in (("a", "a"), ("b", "b"), ("", "none")):
            self.stdout.write(f"{label} {counts.get(key, 0)}")
