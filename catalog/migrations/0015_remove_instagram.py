from django.db import migrations


class Migration(migrations.Migration):
    """Instagram links are no longer offered, so the stored Instagram names are dropped."""

    dependencies = [("catalog", "0014_social_links")]

    operations = [
        migrations.RemoveField(model_name="business", name="instagram_handle"),
        migrations.RemoveField(model_name="customer", name="instagram"),
    ]
