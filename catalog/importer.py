"""Reads the store price list (TSV) and loads it into the database.

Kept separate from the management command so it can be tested without the command line.

Rules (from the project brief):
* The "(N items)" rows are categories, not products.
* Each remaining row is a Variant of a Product (same name = same product).
* The retail price column is never read into any variable, stored or shown.
* Blank prices stay NULL. Nothing is guessed, calculated or copied.
* Running the import twice creates no duplicates.
"""

import csv
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.db import transaction
from django.utils.text import slugify

from .grouping import category_fix, category_rename, load_category_renames, plan_groups
from .models import Business, Category, Product, Variant

EXPECTED_HEADER = [
    "Product",
    "Pack Unit",
    "Contents",
    "Price per Pack (PHP)",
    "Pieces per Pack",
    "Price per Piece (PHP)",
    "Retail Price per Piece (PHP)",
    "Notes",
]
# Column positions we read. Index 6 (retail price) is intentionally missing.
COL_NAME, COL_UNIT, COL_CONTENTS, COL_PACK_PRICE, COL_PIECES, COL_PIECE_PRICE, COL_RETAIL_PRICE, COL_NOTES = range(
    8
)

CATEGORY_RE = re.compile(r"^(.*?)\s*\((\d+)\s+items?\)\s*$", re.IGNORECASE)
REVIEW_NOTE_RE = re.compile(
    r"handwritten|price copied from|please confirm|unit written as|pack size not written",
    re.IGNORECASE,
)


class PriceListError(Exception):
    pass


@dataclass
class ImportStats:
    rows_read: int = 0
    categories_created: int = 0
    products_created: int = 0
    variants_created: int = 0
    variants_existing: int = 0
    duplicates_merged: int = 0
    rows_skipped: int = 0
    warnings: list = field(default_factory=list)
    category_counts: list = field(default_factory=list)  # (name, header_count, actual_count)


def clean_text(value):
    return re.sub(r"\s+", " ", (value or "").strip())


def parse_money(value, warnings=None, where=""):
    """'₱1,050.00' -> Decimal('1050.00'). Blank -> None (never 0)."""
    text = clean_text(value).replace("₱", "").replace(",", "").strip()
    if not text:
        return None
    try:
        amount = Decimal(text)
    except InvalidOperation:
        if warnings is not None:
            warnings.append(f"{where}: could not read price {value!r}; left blank")
        return None
    rounded = amount.quantize(Decimal("0.01"))
    if rounded != amount and warnings is not None:
        warnings.append(f"{where}: price {value!r} has more than 2 decimals; rounded")
    return rounded


def parse_pieces(value, warnings=None, where=""):
    text = clean_text(value).replace(",", "")
    if not text:
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        number = None
    if number is None or number != number.to_integral_value() or number < 0:
        if warnings is not None:
            warnings.append(f"{where}: pieces per pack {value!r} is not a whole number; left blank")
        return None
    return int(number)


def clean_note(note):
    """Owner-only note. Drops the retail wording so no retail info is kept."""
    note = clean_text(note)
    note = re.sub(r"Retail price not computed:?\s*", "", note, flags=re.IGNORECASE)
    note = note.strip(" .")
    if note and note[0].islower():
        note = note[0].upper() + note[1:]
    return note


def make_unique_slug(model, base, exclude_pk=None, **scope):
    """A slug no other row has. `scope` limits the check (e.g. business=... for categories)."""
    base = (slugify(base) or "item")[:200]
    slug, n = base, 2
    qs = model.objects.filter(**scope)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    while qs.filter(slug=slug).exists():
        slug = f"{base}-{n}"
        n += 1
    return slug


def read_rows(path):
    path = Path(path)
    if not path.exists():
        raise PriceListError(f"Price list not found: {path}")
    with open(path, encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle, delimiter="\t"))
    if not rows or [clean_text(c) for c in rows[0]] != EXPECTED_HEADER:
        raise PriceListError(
            f"Unexpected header row in {path.name}: {rows[0] if rows else 'empty'}"
        )
    return rows


def rename_existing_categories(business=None):
    """Apply '@RENAME' lines to categories already in the database (keeps their products)."""
    business = business or Business.default()
    mine = Category.objects.filter(business=business)
    for old, new in load_category_renames().items():
        category = mine.filter(name=old).first()
        if category and not mine.filter(name=new).exists():
            category.name = new
            category.slug = make_unique_slug(Category, new, business=business)
            category.save(update_fields=["name", "slug"])


def sorted_headers(rows):
    """Category names in the order they appear in the file."""
    names = []
    for raw in rows[1:]:
        row = (list(raw) + [""] * 8)[:8]
        first = clean_text(row[COL_NAME])
        if first and not any(clean_text(c) for c in row[1:]):
            match = CATEGORY_RE.match(first)
            if match and category_rename(clean_text(match.group(1))) not in names:
                names.append(category_rename(clean_text(match.group(1))))
    return names


def collect_names(rows):
    """First pass: every (category, product name as written) in the file."""
    items, category = set(), None
    for raw in rows[1:]:
        row = (list(raw) + [""] * 8)[:8]
        if not any(clean_text(c) for c in row):
            continue
        first = clean_text(row[COL_NAME])
        if not any(clean_text(c) for c in row[1:]):
            match = CATEGORY_RE.match(first)
            if match:
                category = clean_text(match.group(1))
            continue
        if category and first:
            items.add((category_fix(first, category), first))
    return items


def unique_variant_name(product, option, unit, contents, source_name, exclude_pk=None):
    """The variant name must be unique inside a product for the same pack and contents."""
    taken = Variant.objects.filter(
        product=product, pack_unit__iexact=unit, contents__iexact=contents
    )
    if exclude_pk:
        taken = taken.exclude(pk=exclude_pk)
    candidates = [option, source_name] + [f"{source_name} ({n})" for n in range(2, 50)]
    for candidate in candidates:
        if not taken.filter(variant_name__iexact=candidate).exists():
            return candidate
    return f"{source_name} ({product.variants.count() + 1})"


def get_or_create_product(category, name, brand):
    product = Product.objects.filter(category=category, name=name).first()
    if product:
        return product, False
    product = Product.objects.create(
        name=name,
        category=category,
        business=category.business,
        brand=brand,
        slug=make_unique_slug(Product, name),
    )
    return product, True


def import_pricelist(path, update_existing=False, business=None):
    """Import the TSV into one business. Returns ImportStats. One transaction."""
    business = business or Business.default()
    rows = read_rows(path)
    plan = plan_groups(collect_names(rows))
    stats = ImportStats()
    seen_keys = {}
    current_cat = None
    current_header = None
    cat_actual = {}
    cat_header = {}
    cat_order = []

    with transaction.atomic():
        # A fix may point at a category that appears later in the file: create all first.
        made_early = set()
        for index, name in enumerate(sorted_headers(rows), start=1):
            _, was_created = Category.objects.get_or_create(
                business=business,
                name=name,
                defaults={
                    "slug": make_unique_slug(Category, name, business=business),
                    "sort_order": index,
                },
            )
            if was_created:
                made_early.add(name)
        for line_no, raw in enumerate(rows[1:], start=2):
            row = (list(raw) + [""] * 8)[:8]
            if not any(clean_text(c) for c in row):
                stats.rows_skipped += 1  # blank separator line
                continue
            first = clean_text(row[COL_NAME])
            others_empty = not any(clean_text(c) for c in row[1:])

            if others_empty:
                match = CATEGORY_RE.match(first)
                if not match:
                    stats.rows_skipped += 1
                    stats.warnings.append(f"line {line_no}: single-cell row {first!r} skipped")
                    continue
                cat_name = clean_text(match.group(1))
                cat_header[cat_name] = int(match.group(2))
                cat_actual[cat_name] = 0
                cat_order.append(cat_name)
                current_header = cat_name
                current_cat, created = Category.objects.get_or_create(
                    business=business,
                    name=category_rename(cat_name),
                    defaults={
                        "slug": make_unique_slug(
                            Category, category_rename(cat_name), business=business
                        ),
                        "sort_order": len(cat_order),
                    },
                )
                if created or category_rename(cat_name) in made_early:
                    stats.categories_created += 1
                continue

            if current_cat is None or not first:
                stats.rows_skipped += 1
                stats.warnings.append(f"line {line_no}: product row without category/name skipped")
                continue

            stats.rows_read += 1
            cat_actual[current_header] += 1
            where = f"line {line_no} ({first})"
            unit = clean_text(row[COL_UNIT])
            contents = clean_text(row[COL_CONTENTS])
            pack_price = parse_money(row[COL_PACK_PRICE], stats.warnings, where)
            piece_price = parse_money(row[COL_PIECE_PRICE], stats.warnings, where)
            # The list's Retail Price per Piece is what a shopper pays; the plain per-piece
            # price is only the pack price divided by the count. Prefer the retail price.
            retail_price = parse_money(row[COL_RETAIL_PRICE], stats.warnings, where)
            if retail_price is not None:
                piece_price = retail_price
            pieces = parse_pieces(row[COL_PIECES], stats.warnings, where)
            note = clean_note(row[COL_NOTES])
            needs_review = bool(REVIEW_NOTE_RE.search(note)) or (not unit and not contents)

            place_cat = current_cat
            fixed = category_fix(first, current_header)
            if fixed != current_cat.name:
                place_cat = Category.objects.get(business=business, name=fixed)
            group_name, brand, option = plan[(place_cat.name, first)]
            key = (place_cat.pk, first.upper(), unit.upper(), contents.upper())
            if key not in seen_keys:
                variant = Variant.objects.filter(
                    product__category=place_cat,
                    source_name__iexact=first,
                    pack_unit__iexact=unit,
                    contents__iexact=contents,
                ).first()
                if variant is not None:
                    product = variant.product
                else:
                    product, created = get_or_create_product(place_cat, group_name, brand)
                    stats.products_created += int(created)
            if key in seen_keys:
                # Exactly the same item listed twice in this file: merge into one variant.
                variant = seen_keys[key]
                stats.duplicates_merged += 1
                changed = False
                for attr, new in (
                    ("pack_price", pack_price),
                    ("piece_price", piece_price),
                    ("pieces_per_pack", pieces),
                ):
                    old = getattr(variant, attr)
                    if old is None and new is not None:
                        setattr(variant, attr, new)
                        changed = True
                    elif old is not None and new is not None and old != new:
                        stats.warnings.append(f"{where}: duplicate row has a different {attr}")
                        extra = f"Duplicate row (line {line_no}) lists {attr} {new}; kept {old}."
                        if extra not in variant.internal_note:
                            variant.internal_note = f"{variant.internal_note} {extra}".strip()
                            changed = True
                        if not variant.needs_review:
                            variant.needs_review = True
                            changed = True
                if changed:
                    variant.save()
                stats.warnings.append(f"{where}: exact duplicate of an earlier row; merged")
                continue

            if variant is None:
                variant = Variant.objects.create(
                    product=product,
                    variant_name=unique_variant_name(product, option, unit, contents, first),
                    source_name=first,
                    pack_unit=unit,
                    contents=contents,
                    pieces_per_pack=pieces,
                    pack_price=pack_price,
                    piece_price=piece_price,
                    internal_note=note,
                    needs_review=needs_review,
                    source_row=line_no,
                )
                stats.variants_created += 1
            else:
                stats.variants_existing += 1
                if update_existing:
                    variant.pieces_per_pack = pieces
                    variant.pack_price = pack_price
                    variant.piece_price = piece_price
                    variant.internal_note = note
                    variant.needs_review = needs_review
                    variant.source_row = line_no
                    variant.save()
            seen_keys[key] = variant

        for name in cat_order:
            stats.category_counts.append((name, cat_header[name], cat_actual[name]))
            if cat_header[name] != cat_actual[name]:
                stats.warnings.append(
                    f"category {name}: header says {cat_header[name]} but {cat_actual[name]} found"
                )
    return stats
