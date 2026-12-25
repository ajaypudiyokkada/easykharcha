from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("businesses", "0029_count_mode")]

    operations = [
        migrations.AddField(
            model_name="businesssettings",
            name="managers_edit_menu",
            field=models.BooleanField(default=False),
        ),
    ]
