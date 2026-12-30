from django.db import migrations, models


def facebook_url(handle):
    handle = (handle or "").strip()
    if not handle:
        return None
    if handle.isdigit():
        return f"https://www.facebook.com/profile.php?id={handle}"
    return f"https://www.facebook.com/{handle}"


def copy_links(apps, schema_editor):
    """The old single Facebook/Messenger names become the first pasted link."""
    Business = apps.get_model("catalog", "Business")
    for business in Business.objects.all():
        url = facebook_url(business.facebook_page or business.messenger_handle)
        if url:
            business.social_urls = [url]
            business.save(update_fields=["social_urls"])
    Customer = apps.get_model("catalog", "Customer")
    for customer in Customer.objects.exclude(messenger=""):
        url = facebook_url(customer.messenger)
        if url:
            customer.social_urls = [url]
            customer.save(update_fields=["social_urls"])


class Migration(migrations.Migration):
    """Owners and shoppers paste links to any social site. Automatic Messenger messages are gone."""

    dependencies = [("catalog", "0021_storefront_text")]

    operations = [
        migrations.AddField(model_name="business", name="social_urls",
                            field=models.JSONField(blank=True, default=list)),
        migrations.AddField(model_name="customer", name="social_urls",
                            field=models.JSONField(blank=True, default=list)),
        migrations.RunPython(copy_links, migrations.RunPython.noop),
        migrations.RemoveField(model_name="business", name="facebook_page"),
        migrations.RemoveField(model_name="business", name="messenger_handle"),
        migrations.RemoveField(model_name="customer", name="messenger"),
        migrations.RemoveField(model_name="customer", name="pref_order_messenger"),
    ]
