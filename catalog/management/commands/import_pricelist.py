from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from catalog.importer import PriceListError, import_pricelist
from catalog.models import Business, ImportRun, Product, Variant

DEFAULT_FILE = "data/Emel_James_Store_Price_List_-_All_Items.tsv"


def build_report(run, stats, source, business):
    total_header = sum(h for _, h, _ in stats.category_counts)
    total_actual = sum(a for _, _, a in stats.category_counts)
    v = Variant.objects.filter(product__business=business)
    lines = [
        f"# Import report - {run.timestamp:%Y-%m-%d %H:%M}",
        "",
        f"Source file: `{source.name}`",
        "",
        "## Counts",
        f"- Product rows read: {stats.rows_read}",
        f"- Categories created: {stats.categories_created}",
        f"- Products created: {stats.products_created}",
        f"- Variants created: {stats.variants_created}",
        f"- Variants already existing (left unchanged): {stats.variants_existing}",
        f"- Exact duplicate rows merged: {stats.duplicates_merged}",
        f"- Rows skipped (blank lines etc.): {stats.rows_skipped}",
        "",
        "## Category check",
        "| Category | Header says | Rows found |",
        "|---|---|---|",
    ]
    for name, header, actual in stats.category_counts:
        flag = "" if header == actual else "  MISMATCH"
        lines.append(f"| {name} | {header} | {actual}{flag} |")
    lines += [
        f"| **Total** | **{total_header}** | **{total_actual}** |",
        "",
        f"Header total equals rows found: **{'YES' if total_header == total_actual else 'NO'}**",
        "",
        "## Database state after import",
        f"- Products: {Product.objects.filter(business=business).count()}",
        f"- Variants: {v.count()}",
        f"- Variants with no pack price: {v.filter(pack_price__isnull=True).count()}",
        f"- Variants with no piece price: {v.filter(piece_price__isnull=True).count()}",
        f"- Variants with no pack unit: {v.filter(pack_unit='').count()}",
        f"- Variants flagged needs_review: {v.filter(needs_review=True).count()}",
        "- Retail price column: not read, not stored",
        "",
        f"## Warnings ({len(stats.warnings)})",
    ]
    lines += [f"- {w}" for w in stats.warnings] or ["- none"]
    return "\n".join(lines) + "\n"


class Command(BaseCommand):
    help = "Import the store price list TSV into products and variants (safe to run twice)."

    def add_arguments(self, parser):
        parser.add_argument("--file", default=DEFAULT_FILE, help="Path to the TSV file")
        parser.add_argument(
            "--business",
            default=None,
            help="Slug of the business to import into (default: the original Emel James Store)",
        )
        parser.add_argument(
            "--update",
            action="store_true",
            help="Also overwrite prices/notes of variants that already exist "
            "(off by default so owner edits are not lost)",
        )

    def handle(self, *args, **options):
        source = Path(options["file"])
        if not source.is_absolute():
            source = Path(settings.BASE_DIR) / source
        if options["business"]:
            business = Business.objects.filter(slug=options["business"]).first()
            if business is None:
                raise CommandError(f"No business with slug '{options['business']}'.")
        else:
            business = Business.default()
        try:
            stats = import_pricelist(source, update_existing=options["update"], business=business)
        except PriceListError as exc:
            raise CommandError(str(exc)) from exc

        run = ImportRun.objects.create(
            business=business,
            source_file=source.name,
            rows_read=stats.rows_read,
            categories_created=stats.categories_created,
            products_created=stats.products_created,
            variants_created=stats.variants_created,
            variants_existing=stats.variants_existing,
            duplicates_merged=stats.duplicates_merged,
            rows_skipped=stats.rows_skipped,
            warnings="\n".join(stats.warnings),
        )
        report = build_report(run, stats, source, business)
        reports = Path(settings.BASE_DIR) / "reports"
        reports.mkdir(exist_ok=True)
        path = reports / f"import_report_{timezone.localtime():%Y%m%d_%H%M%S}.md"
        path.write_text(report, encoding="utf-8")
        (reports / "latest_import_report.md").write_text(report, encoding="utf-8")
        run.report_path = str(path)
        run.save(update_fields=["report_path"])

        self.stdout.write(self.style.SUCCESS(f"Import done. Report: {path}"))
        self.stdout.write(
            f"rows read {stats.rows_read}, products created {stats.products_created}, "
            f"variants created {stats.variants_created}, existing {stats.variants_existing}, "
            f"duplicates merged {stats.duplicates_merged}, warnings {len(stats.warnings)}"
        )
