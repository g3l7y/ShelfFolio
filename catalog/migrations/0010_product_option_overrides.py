from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0009_business_price_and_sales_options"),
    ]

    operations = [
        migrations.AddField(
            model_name="product",
            name=name,
            field=models.BooleanField(blank=True, null=True),
        )
        for name in ("show_pack_price", "show_retail_price", "sell_pack", "sell_retail")
    ]
