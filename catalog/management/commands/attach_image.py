from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from catalog.images import open_checked, set_product_image, write_manifest
from catalog.models import Product


class Command(BaseCommand):
    help = (
        "Attach a picture file you already have (and are allowed to use) to one product. "
        "You must say where it came from and what permission covers it."
    )

    def add_arguments(self, parser):
        parser.add_argument("product", help="Product slug")
        parser.add_argument("file", help="Path to a JPG, PNG or WebP file")
        parser.add_argument("--source-url", required=True, help="Page the picture came from")
        parser.add_argument("--license", required=True, help="License or permission note")

    def handle(self, *args, **options):
        product = Product.objects.filter(slug=options["product"]).first()
        if product is None:
            raise CommandError(f"No product with slug '{options['product']}'.")
        path = Path(options["file"])
        if not path.is_file():
            raise CommandError(f"File not found: {path}")
        try:
            with open(path, "rb") as handle:
                img = open_checked(handle)
                set_product_image(
                    product,
                    img,
                    Product.ImageKind.BRAND_SOURCED,
                    source_url=options["source_url"],
                    license_note=options["license"],
                )
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc
        write_manifest(Path(settings.BASE_DIR) / "image_manifest.csv")
        self.stdout.write(self.style.SUCCESS(f"Picture attached to {product.name}."))
