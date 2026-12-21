"""Moves everything that exists today under one Business: the original Emel James Store."""

from django.conf import settings
from django.db import migrations
from django.utils import timezone


def forwards(apps, schema_editor):
    Business = apps.get_model("catalog", "Business")
    Category = apps.get_model("catalog", "Category")
    Product = apps.get_model("catalog", "Product")
    ImportRun = apps.get_model("catalog", "ImportRun")
    User = apps.get_model(*settings.AUTH_USER_MODEL.split("."))

    owner = User.objects.filter(groups__name="Owner").order_by("pk").first()
    business, _ = Business.objects.get_or_create(
        slug=settings.DEFAULT_BUSINESS_SLUG,
        defaults={
            "name": settings.SHOP_NAME,
            "owner": owner,
            "email": getattr(owner, "email", "") or "",
            "business_type": "others",
            "business_type_other": "School & office supplies store",
            "template": "classic",
            "is_published": True,
            "published_at": timezone.now(),
        },
    )
    Category.objects.filter(business__isnull=True).update(business=business)
    Product.objects.filter(business__isnull=True).update(business=business)
    ImportRun.objects.filter(business__isnull=True).update(business=business)


def backwards(apps, schema_editor):
    pass  # the Business rows are dropped together with the table by 0004


class Migration(migrations.Migration):
    dependencies = [("catalog", "0004_business")]
    operations = [migrations.RunPython(forwards, backwards)]
