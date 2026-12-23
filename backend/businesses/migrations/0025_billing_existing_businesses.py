from django.db import migrations


def set_states(apps, schema_editor):
    Business = apps.get_model("businesses", "Business")
    # Businesses on Free become Growth, paid, with no end date, so nothing breaks for them (an admin
    # adjusts each one). Everyone else keeps their plan and dates: a trial stays a trial, a plan set by
    # hand is treated as paid.
    Business.objects.filter(plan="free").update(
        plan="growth",
        billing_status="paid",
        is_trial=False,
        plan_ends_at=None,
        paid_until=None,
    )
    Business.objects.exclude(plan="free").filter(is_trial=True).update(billing_status="trial")
    Business.objects.exclude(plan="free").filter(is_trial=False).update(billing_status="paid")


class Migration(migrations.Migration):
    dependencies = [
        ("businesses", "0024_billing_states"),
    ]

    operations = [migrations.RunPython(set_states, migrations.RunPython.noop)]
