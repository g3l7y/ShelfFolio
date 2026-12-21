from django.db import migrations


def merge_messenger_into_facebook(apps, schema_editor):
    """One profile link now powers both buttons. Copy the old Messenger name only where there is
    no Facebook name yet; nothing existing is overwritten or deleted."""
    Business = apps.get_model("catalog", "Business")
    for business in Business.objects.filter(facebook_page="").exclude(messenger_handle=""):
        business.facebook_page = business.messenger_handle
        business.save(update_fields=["facebook_page"])


class Migration(migrations.Migration):
    dependencies = [("catalog", "0017_shopper_settings")]
    operations = [migrations.RunPython(merge_messenger_into_facebook, migrations.RunPython.noop)]
