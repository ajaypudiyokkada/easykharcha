"""Read-only: per business, how many stock items are kitchen consumables and how many made-here dishes
are "Recipe needed" because their recipe holds only consumables (the ones the consumables migration
moved back). Run after migrating:  python manage.py consumables_report"""

from django.core.management.base import BaseCommand
from django.db.models import Count, Q

from businesses.models import Business


class Command(BaseCommand):
    help = (
        "Per business: consumable items, and dishes now 'Recipe needed' with only consumable lines."
    )

    def handle(self, *args, **options):
        self.stdout.write(f"{'business':32} {'items':>6} {'marked':>7} {'moved back':>11}")
        for business in Business.objects.order_by("id"):
            marked = business.stock_items.filter(is_consumable=True)
            moved_back = (
                business.sell_items.filter(active=True, item_kind="made", recipe_status="none")
                .annotate(
                    lines=Count("ingredients", distinct=True),
                    mains=Count(
                        "ingredients",
                        filter=Q(ingredients__stock_item__is_consumable=False),
                        distinct=True,
                    ),
                    n_bases=Count("bases", distinct=True),
                )
                .filter(lines__gt=0, mains=0, n_bases=0)
            )
            self.stdout.write(
                f"{business.id}: {business.name[:26]:26} {business.stock_items.count():6d} "
                f"{marked.count():7d} {moved_back.count():11d}"
            )
            for dish in moved_back[:20]:
                self.stdout.write(f"      moved back: {dish.name}")
            names = list(marked.values_list("name", flat=True)[:12])
            if names:
                self.stdout.write(f"      marked: {', '.join(names)}")
