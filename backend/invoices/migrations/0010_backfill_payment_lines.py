"""Step P1: every existing paid invoice gets exactly one payment line (its current mode, the whole
total, its proof moved onto the line). Unpaid invoices get none. Safe to run twice: an invoice that
already has a line is skipped. The old `payment_mode` and `proof` columns are left as they were."""

from django.db import migrations

BATCH = 500


def backfill(apps, schema_editor):
    Invoice = apps.get_model("invoices", "Invoice")
    InvoicePayment = apps.get_model("invoices", "InvoicePayment")
    paid = (
        Invoice.objects.filter(payment_status="paid")
        .exclude(payment_mode="")
        .filter(payments__isnull=True)
        .only("id", "total", "payment_mode", "proof_id", "paid_by_id", "created_by_id", "paid_at")
    )
    batch = []
    for invoice in paid.iterator(chunk_size=BATCH):
        batch.append(
            InvoicePayment(
                invoice_id=invoice.id,
                mode=invoice.payment_mode,
                amount=invoice.total,
                proof_id=invoice.proof_id,
                created_by_id=invoice.paid_by_id or invoice.created_by_id,
            )
        )
        if len(batch) >= BATCH:
            InvoicePayment.objects.bulk_create(batch)
            batch = []
    if batch:
        InvoicePayment.objects.bulk_create(batch)


class Migration(migrations.Migration):
    dependencies = [("invoices", "0009_payment_lines_and_tip")]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
