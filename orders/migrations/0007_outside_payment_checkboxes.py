from django.db import migrations, models


def to_checkboxes(apps, schema_editor):
    """online -> online only; cod -> cash only; either -> both."""
    S = apps.get_model("orders", "OrderSettings")
    S.objects.filter(outside_pay="online").update(accept_online=True, accept_cod=False)
    S.objects.filter(outside_pay="cod").update(accept_online=False, accept_cod=True)
    S.objects.filter(outside_pay="either").update(accept_online=True, accept_cod=True)


def to_choice(apps, schema_editor):
    S = apps.get_model("orders", "OrderSettings")
    S.objects.filter(accept_online=True, accept_cod=True).update(outside_pay="either")
    S.objects.filter(accept_online=True, accept_cod=False).update(outside_pay="online")
    S.objects.filter(accept_online=False).update(outside_pay="cod")


class Migration(migrations.Migration):

    dependencies = [
        ("orders", "0006_pickup_hours_and_notes"),
    ]

    operations = [
        migrations.AddField(model_name="ordersettings", name="accept_online", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="ordersettings", name="accept_cod", field=models.BooleanField(default=True)),
        migrations.RunPython(to_checkboxes, to_choice),
        migrations.RemoveField(model_name="ordersettings", name="outside_pay"),
    ]
