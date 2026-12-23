from django.core.management.base import BaseCommand, CommandError

from whatsapp.client import WhatsAppError, template_status


class Command(BaseCommand):
    help = "Shows whether Meta has approved the ek_bill WhatsApp template."

    def handle(self, *args, **options):
        try:
            rows = template_status()
        except WhatsAppError as error:
            raise CommandError(error.message) from None
        if not rows:
            self.stdout.write("ek_bill: not found. Run whatsapp_submit_template first.")
        for row in rows:
            reason = row.get("rejected_reason")
            extra = f" (rejected: {reason})" if reason and reason != "NONE" else ""
            self.stdout.write(
                f"{row.get('name')} [{row.get('language')}] {row.get('category')}: "
                f"{row.get('status')}{extra}"
            )
