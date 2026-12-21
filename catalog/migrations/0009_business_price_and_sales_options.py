from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0008_customer"),
    ]

    operations = [
        migrations.AddField(
            model_name="business",
            name="show_pack_price",
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name="business",
            name="show_retail_price",
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name="business",
            name="sell_pack",
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name="business",
            name="sell_retail",
            field=models.BooleanField(default=True),
        ),
    ]
