"""Moves every business whose plan end date has passed to FREE. The same check also runs whenever a
business's plan is read, so this daily job (cron) just keeps the stored plan honest.
Run: python manage.py expire_trials"""

from django.core.management.base import BaseCommand
from django.utils import timezone

from businesses.models import Business
from businesses.plans import expire_if_due


class Command(BaseCommand):
    help = "Move businesses whose plan (trial) end date has passed to FREE."

    def handle(self, *args, **options):
        now = timezone.now()
        moved = 0
        for business in Business.objects.filter(plan_ends_at__lte=now).exclude(plan="free"):
            if expire_if_due(business, now=now):
                moved += 1
        self.stdout.write(f"{moved} business(es) moved to Free.")
