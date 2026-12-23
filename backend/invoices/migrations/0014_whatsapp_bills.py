from django.db import migrations, models


class Migration(migrations.Migration):
    """Step 1 of 3 (each in its own transaction, so Postgres can alter the table after the rows were
    updated): the token column, empty, and the WhatsApp status fields."""

    dependencies = [
        ("invoices", "0013_guest_tabs"),
    ]

    operations = [
        migrations.AddField(
            model_name="invoice",
            name="public_token",
            field=models.CharField(max_length=64, null=True, editable=False),
        ),
        migrations.AddField(
            model_name="invoice",
            name="wa_status",
            field=models.CharField(
                blank=True,
                choices=[
                    ("queued", "Queued"),
                    ("sent", "Sent"),
                    ("delivered", "Delivered"),
                    ("read", "Read"),
                    ("failed", "Failed"),
                ],
                db_index=True,
                default="",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="invoice",
            name="wa_message_id",
            field=models.CharField(blank=True, db_index=True, default="", max_length=120),
        ),
        migrations.AddField(
            model_name="invoice",
            name="wa_error",
            field=models.CharField(blank=True, default="", max_length=300),
        ),
        migrations.AddField(
            model_name="invoice",
            name="wa_attempts",
            field=models.PositiveSmallIntegerField(default=0),
        ),
    ]
