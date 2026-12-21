from django.db import migrations, models


def existing_shoppers_skip_welcome(apps, schema_editor):
    """Shoppers who already had an account must not get a surprise welcome email."""
    apps.get_model("catalog", "Customer").objects.update(welcome_sent=True)


class Migration(migrations.Migration):
    dependencies = [("catalog", "0015_remove_instagram")]

    operations = [
        migrations.AddField(
            model_name="customer",
            name="username",
            field=models.CharField(blank=True, max_length=30, null=True),
        ),
        migrations.AddField(
            model_name="customer", name="street", field=models.CharField(blank=True, max_length=200)
        ),
        migrations.AddField(
            model_name="customer", name="barangay", field=models.CharField(blank=True, max_length=100)
        ),
        migrations.AddField(
            model_name="customer", name="city", field=models.CharField(blank=True, max_length=100)
        ),
        migrations.AddField(
            model_name="customer", name="province", field=models.CharField(blank=True, max_length=100)
        ),
        migrations.AddField(
            model_name="customer", name="welcome_sent", field=models.BooleanField(default=False)
        ),
        migrations.AddConstraint(
            model_name="customer",
            constraint=models.UniqueConstraint(
                fields=("business", "username"), name="unique_customer_username_per_business"
            ),
        ),
        migrations.RunPython(existing_shoppers_skip_welcome, migrations.RunPython.noop),
    ]
