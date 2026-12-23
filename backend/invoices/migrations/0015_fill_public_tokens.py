import secrets

from django.db import migrations


def fill_tokens(apps, schema_editor):
    Invoice = apps.get_model("invoices", "Invoice")
    for pk in Invoice.objects.filter(public_token__isnull=True).values_list("pk", flat=True):
        Invoice.objects.filter(pk=pk).update(public_token=secrets.token_urlsafe(32))


class Migration(migrations.Migration):
    """Step 2 of 3: every existing bill gets its own random token."""

    dependencies = [
        ("invoices", "0014_whatsapp_bills"),
    ]

    operations = [migrations.RunPython(fill_tokens, migrations.RunPython.noop)]
