"""Moves businesses along their billing states: a trial or paid period that has ended goes to grace
(7 days), then read-only. The same check runs whenever a plan is read, and daily in the worker; this
command is for running it by hand. Run: python manage.py expire_trials"""

from django.core.management.base import BaseCommand
from django.utils import timezone

from businesses.billing import run_billing_cycle


class Command(BaseCommand):
    help = "Move businesses whose trial or paid period has ended to grace or read-only."

    def handle(self, *args, **options):
        moved = run_billing_cycle(now=timezone.now())
        self.stdout.write(f"{moved} business(es) moved.")
