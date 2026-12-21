from django.db import migrations, models


def drop_instagram_contacts(apps, schema_editor):
    apps.get_model("orders", "MessagingContact").objects.filter(channel="instagram").delete()


class Migration(migrations.Migration):
    """Instagram is no longer offered: drop its fields and any linked Instagram contacts."""

    dependencies = [("orders", "0002_messaging_contacts")]

    operations = [
        migrations.RunPython(drop_instagram_contacts, migrations.RunPython.noop),
        migrations.RemoveField(model_name="order", name="instagram"),
        migrations.RemoveField(model_name="ordersettings", name="notify_instagram"),
        migrations.RemoveField(model_name="ordersettings", name="instagram_handle"),
        migrations.AlterField(
            model_name="messagingcontact",
            name="channel",
            field=models.CharField(choices=[("messenger", "Messenger")], max_length=20),
        ),
    ]
