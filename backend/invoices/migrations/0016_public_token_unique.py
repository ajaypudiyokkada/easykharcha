from django.db import migrations, models

import invoices.models


class Migration(migrations.Migration):
    """Step 3 of 3: the token is required and unique from now on."""

    dependencies = [
        ("invoices", "0015_fill_public_tokens"),
    ]

    operations = [
        migrations.AlterField(
            model_name="invoice",
            name="public_token",
            field=models.CharField(
                max_length=64,
                unique=True,
                default=invoices.models.new_public_token,
                editable=False,
            ),
        ),
    ]
