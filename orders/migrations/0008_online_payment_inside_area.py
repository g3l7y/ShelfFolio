from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("orders", "0007_outside_payment_checkboxes"),
    ]

    operations = [
        migrations.AddField(
            model_name="ordersettings",
            name="accept_online_local",
            field=models.BooleanField(default=False),
        ),
    ]
