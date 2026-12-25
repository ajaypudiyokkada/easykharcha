from django.db import migrations, models


def everyone_full(apps, schema_editor):
    """Every business, old and new, counts everything until its owner chooses the short list."""
    apps.get_model("businesses", "BusinessSettings").objects.update(count_mode="full")


class Migration(migrations.Migration):
    dependencies = [("businesses", "0028_daily_list_edited_and_shelf_by_owner")]

    operations = [
        migrations.AddField(
            model_name="businesssettings",
            name="count_mode",
            field=models.CharField(
                choices=[("full", "Full"), ("short", "Short")], default="full", max_length=5
            ),
        ),
        migrations.RunPython(everyone_full, migrations.RunPython.noop),
    ]
