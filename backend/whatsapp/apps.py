from django.apps import AppConfig


class WhatsappConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "whatsapp"

    def ready(self):
        from django.db.models.signals import post_save

        from invoices.models import Invoice

        from .service import on_invoice_saved

        post_save.connect(on_invoice_saved, sender=Invoice, dispatch_uid="whatsapp_queue_bill")
