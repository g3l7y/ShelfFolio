"""Undo the background removal: put every product back on the photo listed in reports/bg_removal_map.csv."""
import csv
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from catalog.models import Product


class Command(BaseCommand):
    help = "Restore the original (with-background) product photos saved before background removal."

    def handle(self, *args, **options):
        path = Path(settings.BASE_DIR) / "reports" / "bg_removal_map.csv"
        n = 0
        for row in csv.DictReader(open(path, encoding="utf-8")):
            p = Product.objects.filter(pk=row["product_id"]).first()
            if p:
                p.image, p.thumbnail = row["old_image"], row["old_thumbnail"]
                p.save(update_fields=["image", "thumbnail", "updated_at"])
                n += 1
        self.stdout.write(f"Restored {n} product photos.")
