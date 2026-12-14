"""Read-only: average input/output tokens and estimated cost per AI call, by kind, from the AiUsage
rows (one row per real AI call). The photo kinds are menu_scan (a menu page), invoice_read (a bill) and
stock_count_read (a count sheet). Costs use the prices stored on each row when it was written.
Run: python manage.py ai_cost_report [--since 2026-11-01]"""

from datetime import date, datetime, time

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Avg, Count, Sum
from django.utils import timezone

from ai.models import AiUsage

PHOTO_KINDS = ("menu_scan", "invoice_read", "stock_count_read")


class Command(BaseCommand):
    help = "Average tokens and estimated cost per AI call, by kind (read-only)."

    def add_arguments(self, parser):
        parser.add_argument("--since", help="Only calls on or after this day, YYYY-MM-DD")

    def handle(self, *args, **options):
        rows = AiUsage.objects.all()
        if options.get("since"):
            try:
                day = date.fromisoformat(options["since"])
            except ValueError as exc:
                raise CommandError("--since must be YYYY-MM-DD.") from exc
            rows = rows.filter(created__gte=timezone.make_aware(datetime.combine(day, time.min)))
        stats = (
            rows.values("kind")
            .annotate(
                calls=Count("id"),
                avg_in=Avg("input_tokens"),
                avg_out=Avg("output_tokens"),
                avg_cost=Avg("est_cost_usd"),
                total_cost=Sum("est_cost_usd"),
            )
            .order_by("kind")
        )
        if not stats:
            self.stdout.write("No AI calls recorded.")
            return
        self.stdout.write("kind | calls | avg in | avg out | avg cost USD | total USD")
        for row in stats:
            mark = " (photo)" if row["kind"] in PHOTO_KINDS else ""
            self.stdout.write(
                f"{row['kind']}{mark} | {row['calls']} | {row['avg_in']:.0f} | "
                f"{row['avg_out']:.0f} | {row['avg_cost']:.4f} | {row['total_cost']:.4f}"
            )
