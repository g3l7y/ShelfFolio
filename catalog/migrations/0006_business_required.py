import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("catalog", "0005_create_default_business")]

    operations = [
        migrations.AlterField(
            model_name="category",
            name="business",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="categories",
                to="catalog.business",
            ),
        ),
        migrations.AlterField(
            model_name="product",
            name="business",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="products",
                to="catalog.business",
            ),
        ),
        migrations.AlterField(
            model_name="category", name="name", field=models.CharField(max_length=120)
        ),
        migrations.AlterField(
            model_name="category", name="slug", field=models.SlugField(max_length=140)
        ),
        migrations.AddConstraint(
            model_name="category",
            constraint=models.UniqueConstraint(
                fields=("business", "name"), name="unique_category_name"
            ),
        ),
        migrations.AddConstraint(
            model_name="category",
            constraint=models.UniqueConstraint(
                fields=("business", "slug"), name="unique_category_slug"
            ),
        ),
    ]
