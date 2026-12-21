from django.db import migrations, models


def to_checkbox(apps, schema_editor):
    """Old rule: blocked only when a limit was set and 'do not allow' was chosen."""
    OrderSettings = apps.get_model("orders", "OrderSettings")
    OrderSettings.objects.filter(beyond_limit="block").exclude(location_limit="none").update(allow_outside=False)


def to_old_fields(apps, schema_editor):
    OrderSettings = apps.get_model("orders", "OrderSettings")
    OrderSettings.objects.filter(allow_outside=False).update(location_limit="home", beyond_limit="block")


class Migration(migrations.Migration):

    dependencies = [
        ("orders", "0004_delivery_and_payment_rules"),
    ]

    operations = [
        migrations.AddField(model_name="ordersettings", name="allow_outside", field=models.BooleanField(default=True)),
        migrations.RunPython(to_checkbox, to_old_fields),
        migrations.RemoveField(model_name="ordersettings", name="beyond_limit"),
        migrations.RemoveField(model_name="ordersettings", name="limit_areas"),
        migrations.RemoveField(model_name="ordersettings", name="location_limit"),
    ]
