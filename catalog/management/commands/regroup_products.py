import csv
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from catalog.grouping import category_fix, load_brands, plan_groups
from catalog.importer import (
    get_or_create_product,
    rename_existing_categories,
    unique_variant_name,
)
from catalog.models import Business, Category, Product, Variant


class Command(BaseCommand):
    help = (
        "Group similar products (sizes/numbers become variants), fill in brands from brands.txt, "
        "and write review files. Safe to run again after editing brands.txt."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Only write the review files")
        parser.add_argument(
            "--business", default=None, help="Slug of the business (default: Emel James Store)"
        )

    def handle(self, *args, **options):
        load_brands.cache_clear()
        business = (
            Business.objects.get(slug=options["business"])
            if options["business"]
            else Business.default()
        )
        if not options["dry_run"]:
            rename_existing_categories(business)
        variants = list(
            Variant.objects.filter(product__business=business)
            .select_related("product", "product__category")
            .order_by("pk")
        )
        for v in variants:
            if not v.source_name:
                v.source_name = v.product.name
        items = {
            (category_fix(v.source_name, v.product.category.name), v.source_name) for v in variants
        }
        plan = plan_groups(items)
        self.write_reports(plan, items)

        if options["dry_run"]:
            self.stdout.write("Dry run: review files written, database not changed.")
            return

        old_product_ids = {v.product_id for v in variants}
        moved = 0
        with transaction.atomic():
            for v in variants:
                category = Category.objects.get(
                    business=business,
                    name=category_fix(v.source_name, v.product.category.name)
                )
                name, brand, option = plan[(category.name, v.source_name)]
                old = v.product
                product, _ = get_or_create_product(category, name, brand)
                if brand and not product.brand:
                    product.brand = brand
                    product.save(update_fields=["brand"])
                if old.pk != product.pk:
                    # carry picture / description over to the new product if it has none
                    changed = []
                    for field in ("image", "description", "image_kind"):
                        if old.image and not product.image and field in ("image", "image_kind"):
                            setattr(product, field, getattr(old, field))
                            changed.append(field)
                        elif field == "description" and old.description and not product.description:
                            product.description = old.description
                            changed.append(field)
                    if changed:
                        product.save(update_fields=changed)
                new_variant_name = unique_variant_name(
                    product, option, v.pack_unit, v.contents, v.source_name, exclude_pk=v.pk
                )
                needs_save = (v.product_id, v.variant_name) != (product.pk, new_variant_name)
                if (
                    needs_save
                    or not Variant.objects.filter(pk=v.pk, source_name=v.source_name).exists()
                ):
                    if not old.is_active and v.is_active:
                        v.is_active, v.removed_at = False, old.removed_at
                    v.product, v.variant_name = product, new_variant_name
                    v.save()
                    moved += 1
            deleted = 0
            for product in Product.objects.filter(pk__in=old_product_ids, variants__isnull=True):
                product.delete()
                deleted += 1
        self.stdout.write(
            self.style.SUCCESS(
                f"Done. Variants moved/updated: {moved}. Empty products removed: {deleted}. "
                f"Products now: {Product.objects.filter(business=business).count()}."
            )
        )

    def write_reports(self, plan, items):
        base = Path(settings.BASE_DIR)
        reports = base / "reports"
        reports.mkdir(exist_ok=True)

        with open(reports / "product_groups.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["category", "name_in_price_list", "product", "brand", "variant_name"])
            for (cat, src), (name, brand, option) in sorted(plan.items()):
                w.writerow([cat, src, name, brand or "", option])

        with open(base / "brand_candidates.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["product_in_price_list", "category", "brand_found", "status"])
            for (cat, src), (_, brand, _) in sorted(plan.items()):
                w.writerow(
                    [src, cat, brand or "", "recognized (brands.txt)" if brand else "no brand"]
                )
