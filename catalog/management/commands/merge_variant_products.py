"""Merge products that are really one product sold in different sizes / colours.

The merges are listed in variant_merges.txt (NEW PRODUCT | BRAND | OLD PRODUCT => VARIANT NAME).
Without --apply nothing is changed; a report is written to reports/variant_merge_report.md.
Prices, stock, pack levels, pictures and cart contents stay on the same variants; the old
product addresses keep working through ProductRedirect.
"""

from collections import defaultdict
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from catalog.importer import get_or_create_product, unique_variant_name
from catalog.models import Business, ImageRecord, Product, ProductRedirect


def read_merges(path):
    merges = defaultdict(list)  # (new name, brand) -> [(old product name, variant name)]
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            head, rest = line.split("=>")
            new_name, brand, old_name = (p.strip() for p in head.split("|"))
        except ValueError:
            raise CommandError(f"variant_merges.txt line {n}: expected 'NEW | BRAND | OLD => VARIANT'")
        old_name, _, only = old_name.partition("::")  # "OLD :: existing variant" moves just those
        rest = rest.strip()
        replace = rest.startswith("!")  # "!name" replaces the old variant name instead of adding to it
        merges[(new_name, brand or None)].append(
            (old_name.strip(), only.strip() or None, rest.lstrip("!").strip(), replace)
        )
    return merges


class Command(BaseCommand):
    help = "Merge same-product-different-size/colour products into one product with variants."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Really change the database")
        parser.add_argument("--file", default=None, help="Merge list (default variant_merges.txt)")
        parser.add_argument("--business", default=None, help="Business slug (default store)")

    def handle(self, *args, **options):
        business = (
            Business.objects.get(slug=options["business"])
            if options["business"]
            else Business.default()
        )
        path = options["file"] or Path(settings.BASE_DIR) / "variant_merges.txt"
        merges = read_merges(path)
        lines, problems = [], []
        plan = []  # (new name, brand, [(product, variant name)])
        for (new_name, brand), items in merges.items():
            found = []
            for old_name, only, vname, replace in items:
                products = list(Product.objects.filter(business=business, name__iexact=old_name))
                if len(products) != 1:
                    problems.append(f"{new_name}: product '{old_name}' found {len(products)} times - skipped")
                    continue
                found.append((products[0], vname, only, replace))
            if len(found) < 2 and not (len(found) == 1 and found[0][0].name.lower() != new_name.lower() or found[0][2]):
                problems.append(f"{new_name}: fewer than 2 products found - skipped")
                continue
            if len({f[0].category_id for f in found}) != 1:
                problems.append(f"{new_name}: products are in different categories - skipped")
                continue
            plan.append((new_name, brand, found))

        lines.append("# Variant merge report\n")
        lines.append("Dry run.\n" if not options["apply"] else "Applied.\n")
        for new_name, brand, found in plan:
            lines.append(f"## {new_name}" + (f" (brand {brand})" if brand else ""))
            for product, vname, only, _r in found:
                for v in product.variants.all():
                    if only and v.variant_name.lower() != only.lower():
                        continue
                    pack = v.pack_unit or v.contents
                    price = f"P{v.pack_price}" if v.pack_price is not None else "no price"
                    lines.append(f"- {product.name} [{pack}, {price}] -> variant '{vname}'")
            lines.append("")
        if problems:
            lines.append("## Problems")
            lines += [f"- {p}" for p in problems]
        report = Path(settings.BASE_DIR) / "reports" / "variant_merge_report.md"
        report.parent.mkdir(exist_ok=True)
        report.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.stdout.write("\n".join(lines))

        if not options["apply"]:
            self.stdout.write("Dry run: database not changed. Add --apply to merge.")
            return

        merged_products = moved_variants = 0
        with transaction.atomic():
            for new_name, brand, found in plan:
                category = found[0][0].category
                target = Product.objects.filter(category=category, name=new_name).first()
                if target is None:
                    donor = next((f[0] for f in found if f[0].image), found[0][0])
                    target, _ = get_or_create_product(category, new_name, brand)
                    for f in Product.OPTION_FIELDS + ("description",):
                        setattr(target, f, getattr(donor, f))
                    if donor.image:
                        target.image, target.thumbnail = donor.image, donor.thumbnail
                        target.image_kind = donor.image_kind
                if brand and not target.brand:
                    target.brand = brand
                target.is_active = any(f[0].is_active for f in found)
                target.save()
                for product, vname, only, replace in found:
                    for v in list(product.variants.all()):
                        if only and v.variant_name.lower() != only.lower():
                            continue
                        option = vname if (replace or not v.variant_name) else f"{vname} / {v.variant_name}"
                        v.variant_name = unique_variant_name(
                            target, option, v.pack_unit, v.contents, v.source_name, exclude_pk=v.pk
                        )
                        v.product = target
                        if not product.is_active and v.is_active:
                            v.is_active, v.removed_at = False, product.removed_at
                        v.save()
                        moved_variants += 1
                    ImageRecord.objects.filter(product=product).update(product=target)
                    if product.pk != target.pk and not product.variants.exists():
                        ProductRedirect.objects.filter(product=product).update(product=target)
                        ProductRedirect.objects.update_or_create(
                            old_slug=product.slug, defaults={"product": target}
                        )
                        product.delete()
                        merged_products += 1
        self.stdout.write(
            self.style.SUCCESS(
                f"Done. Products merged away: {merged_products}. Variants moved: {moved_variants}. "
                f"Products now: {Product.objects.filter(business=business).count()}."
            )
        )
