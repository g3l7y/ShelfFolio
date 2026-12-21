import csv
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from catalog.models import Business, Product


class Command(BaseCommand):
    help = (
        "Write reports/photo_worklist.csv: every product that still has an illustration (or no "
        "picture), with a suggested search phrase and the file name to save its photo under."
    )

    def add_arguments(self, parser):
        parser.add_argument("--business", default=None, help="Business slug (default: original)")

    def handle(self, *args, **options):
        business = (
            Business.objects.get(slug=options["business"])
            if options["business"]
            else Business.default()
        )
        todo = (
            Product.objects.filter(business=business, is_active=True)
            .exclude(image_kind__in=[Product.ImageKind.BRAND_SOURCED, Product.ImageKind.UPLOADED])
            .select_related("category")
            .order_by("brand", "name")
        )
        out = Path(settings.BASE_DIR) / "reports"
        out.mkdir(exist_ok=True)
        path = out / "photo_worklist.csv"
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                ["save_photo_as", "product", "brand", "category", "search_phrase", "source_url"]
            )
            n = 0
            for p in todo:
                phrase = f"{p.brand + ' ' if p.brand else ''}{p.name}".strip()
                writer.writerow(
                    [p.slug + ".jpg", p.name, p.brand or "", p.category.name, phrase, ""]
                )
                n += 1
        self.stdout.write(self.style.SUCCESS(f"{n} products need photos. Written to {path}"))
