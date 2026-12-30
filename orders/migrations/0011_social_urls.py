from django.db import migrations, models


def copy_links(apps, schema_editor):
    Order = apps.get_model("orders", "Order")
    for order in Order.objects.exclude(messenger=""):
        handle = order.messenger.strip()
        order.social_urls = [
            f"https://www.facebook.com/profile.php?id={handle}" if handle.isdigit()
            else f"https://www.facebook.com/{handle}"
        ]
        order.save(update_fields=["social_urls"])


class Migration(migrations.Migration):
    """Automatic Messenger messages are gone: no linked chats, codes or Messenger settings."""

    dependencies = [
        ("orders", "0010_extra_payment"),
        ("catalog", "0022_social_urls"),
    ]

    operations = [
        migrations.DeleteModel(name="MessagingContact"),
        migrations.AddField(model_name="order", name="social_urls",
                            field=models.JSONField(blank=True, default=list)),
        migrations.RunPython(copy_links, migrations.RunPython.noop),
        migrations.RemoveField(model_name="order", name="messenger"),
        migrations.RemoveField(model_name="ordersettings", name="notify_messenger"),
        migrations.RemoveField(model_name="ordersettings", name="messenger_handle"),
        migrations.RemoveField(model_name="ordersettings", name="link_code"),
    ]
