from django.core.management.base import BaseCommand, CommandError

from whatsapp.client import WhatsAppError, submit_template


class Command(BaseCommand):
    help = "Creates the ek_bill WhatsApp template (utility, English) through Meta's Template API."

    def handle(self, *args, **options):
        try:
            answer = submit_template()
        except WhatsAppError as error:
            raise CommandError(error.message) from None
        self.stdout.write(
            f"Submitted ek_bill: id {answer.get('id', '?')}, status {answer.get('status', '?')}. "
            "Check approval with: python manage.py whatsapp_template_status"
        )
