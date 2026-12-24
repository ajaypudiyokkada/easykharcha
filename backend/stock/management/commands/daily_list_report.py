"""Read-only: what each business counts every day, and what EK's picker would choose now.

    python manage.py daily_list_report [--business ID]

Changes nothing. A business whose owner edited the list is marked "edited" and is never re-picked."""

from django.core.management.base import BaseCommand

from businesses.models import Business
from stock.count_lists import pick_daily_items
from stock.models import CountFrequency, StockItem


class Command(BaseCommand):
    help = "Print each business's daily count list and what the picker would choose now."

    def add_arguments(self, parser):
        parser.add_argument("--business", type=int, default=None)

    def handle(self, *args, **options):
        businesses = Business.objects.order_by("id")
        if options["business"]:
            businesses = businesses.filter(id=options["business"])
        for business in businesses:
            items = list(StockItem.objects.filter(business=business, active=True).order_by("name"))
            if not items:
                continue
            edited_at = business.settings.daily_list_edited_at
            current = {i.id for i in items if i.count_frequency == CountFrequency.DAILY}
            picks = pick_daily_items(business, items)
            names = {i.id: i.name for i in items}
            self.stdout.write(
                f"#{business.id} {business.name}: {len(current)} daily now, picker would choose "
                f"{len(picks)}"
                + (f", EDITED by the owner on {edited_at:%d %b %Y}" if edited_at else "")
            )
            self.stdout.write("  now:   " + ", ".join(sorted(names[i] for i in current)))
            self.stdout.write("  picks: " + ", ".join(sorted(names[i] for i in picks)))
