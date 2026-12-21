from decimal import Decimal
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import call_command

from catalog.importer import PriceListError, import_pricelist, parse_money
from catalog.models import Category, Product, Variant

HEADER = (
    "Product\tPack Unit\tContents\tPrice per Pack (PHP)\tPieces per Pack\t"
    "Price per Piece (PHP)\tRetail Price per Piece (PHP)\tNotes"
)

SAMPLE = "\r\n".join(
    [
        HEADER,
        "PAPER (3 items)\t\t\t\t\t\t\t",
        "BOND PAPER\t1 REAM\t500 SHEETS\t₱1,050.00\t500\t₱2.10\t₱3.00\t",
        "BOND PAPER\t1 CASE\t10 REAMS\t\t\t\t\tNo price on list",
        "NO UNIT THING\t\t12 PCS\t₱90.00\t12\t₱7.50\t₱9.99\tHandwritten row",
        "",
        "TAPES (2 items)\t\t\t\t\t\t\t",
        "SCOTCH TAPE\t1 ROLL\t\t₱15.00\t\t\t₱20.00\tPrice copied from: X. "
        "Retail price not computed: pieces per pack unclear",
        "SCOTCH TAPE\t1 ROLL\t\t₱15.00\t\t\t₱20.00\tPrice copied from: X",
        "MYSTERY\t\t\t\t\t\t\t",
    ]
)


@pytest.fixture
def sample_file(tmp_path):
    path = tmp_path / "sample.tsv"
    path.write_text(SAMPLE, encoding="utf-8")
    return path


def test_parse_money_handles_peso_and_commas_and_blank():
    assert parse_money("₱1,050.00") == Decimal("1050.00")
    assert parse_money("") is None
    assert parse_money("   ") is None


@pytest.mark.django_db
def test_categories_are_not_products_and_counts_match(sample_file):
    stats = import_pricelist(sample_file)
    assert Category.objects.count() == 2
    assert not Product.objects.filter(name__icontains="items)").exists()
    assert stats.category_counts == [("PAPER", 3, 3), ("TAPES", 2, 2)]


@pytest.mark.django_db
def test_rows_group_into_products_and_variants(sample_file):
    import_pricelist(sample_file)
    bond = Product.objects.get(name="BOND PAPER")
    assert bond.variants.count() == 2


@pytest.mark.django_db
def test_blank_prices_stay_null_never_zero(sample_file):
    import_pricelist(sample_file)
    case = Variant.objects.get(pack_unit="1 CASE")
    assert case.pack_price is None and case.piece_price is None
    assert not Variant.objects.filter(pack_price=0).exists()
    assert Variant.objects.get(pack_unit="1 REAM").pack_price == Decimal("1050.00")


@pytest.mark.django_db
def test_list_retail_price_becomes_the_per_piece_price(sample_file):
    """The list's Retail Price per Piece is used as the per-piece price when it exists."""
    import_pricelist(sample_file)
    field_names = {f.name for f in Variant._meta.get_fields()}
    assert not any("retail" in name for name in field_names)  # no separate retail field
    stored = set(Variant.objects.values_list("piece_price", flat=True))
    assert stored & {Decimal("3.00"), Decimal("9.99"), Decimal("20.00")}
    assert not any("retail" in v.internal_note.lower() for v in Variant.objects.all())


@pytest.mark.django_db
def test_empty_pack_unit_imports_and_label_uses_contents(sample_file):
    import_pricelist(sample_file)
    v = Variant.objects.get(contents="12 PCS")
    assert v.pack_unit == ""
    assert v.label == "12 PCS"
    assert v.needs_review  # handwritten


@pytest.mark.django_db
def test_notes_flag_review_and_stay_internal(sample_file):
    import_pricelist(sample_file)
    tape = Variant.objects.get(product__name="SCOTCH TAPE")
    assert tape.needs_review  # "Price copied from" rows need review
    assert Variant.objects.get(pack_unit="1 CASE").needs_review is False


@pytest.mark.django_db
def test_exact_duplicate_rows_are_merged(sample_file):
    stats = import_pricelist(sample_file)
    assert Variant.objects.filter(product__name="SCOTCH TAPE").count() == 1
    assert stats.duplicates_merged == 1


@pytest.mark.django_db
def test_import_is_idempotent(sample_file):
    import_pricelist(sample_file)
    before = (Category.objects.count(), Product.objects.count(), Variant.objects.count())
    second = import_pricelist(sample_file)
    after = (Category.objects.count(), Product.objects.count(), Variant.objects.count())
    assert before == after
    assert second.variants_created == 0 and second.products_created == 0


@pytest.mark.django_db
def test_rerun_does_not_overwrite_owner_edits(sample_file):
    import_pricelist(sample_file)
    v = Variant.objects.get(pack_unit="1 REAM")
    v.pack_price = Decimal("999.00")
    v.save()
    import_pricelist(sample_file)
    v.refresh_from_db()
    assert v.pack_price == Decimal("999.00")


@pytest.mark.django_db
def test_missing_file_gives_clear_error(tmp_path):
    with pytest.raises(PriceListError):
        import_pricelist(tmp_path / "nope.tsv")


@pytest.mark.django_db
def test_out_of_stock_rules():
    cat = Category.objects.create(name="C", slug="c")
    p = Product.objects.create(name="P", slug="p", category=cat)
    v = Variant.objects.create(product=p, pack_unit="1 PC")
    assert not v.is_out_of_stock  # every variant starts in stock
    v.stock_qty = 0
    assert v.is_out_of_stock  # quantity 0 means out of stock automatically
    v.stock_qty = 5
    v.in_stock = False
    assert v.is_out_of_stock  # owner marked it


@pytest.mark.django_db
def test_soft_remove_and_restore():
    cat = Category.objects.create(name="C", slug="c")
    p = Product.objects.create(name="P", slug="p", category=cat)
    p.soft_remove()
    assert Product.objects.get(pk=p.pk).is_active is False
    p.restore()
    assert Product.objects.get(pk=p.pk).is_active is True


# ---- Tests against the real price list (skipped if the file is not present) ----

REAL = Path(settings.BASE_DIR) / "data" / "Emel_James_Store_Price_List_-_All_Items.tsv"
real_only = pytest.mark.skipif(not REAL.exists(), reason="real price list not present")


@real_only
@pytest.mark.django_db
def test_real_file_category_counts_and_totals():
    stats = import_pricelist(REAL)
    assert len(stats.category_counts) == 17
    assert all(header == actual for _, header, actual in stats.category_counts)
    assert sum(h for _, h, _ in stats.category_counts) == 1019
    assert stats.rows_read == 1019
    assert stats.variants_created + stats.duplicates_merged == 1019


@real_only
@pytest.mark.django_db
def test_real_file_blank_prices_and_no_retail():
    import_pricelist(REAL)
    assert Variant.objects.filter(pack_price__isnull=True).count() == 152
    assert not Variant.objects.filter(pack_price=0).exists()
    assert not Variant.objects.filter(internal_note__icontains="retail").exists()


@real_only
@pytest.mark.django_db
def test_real_file_import_command_twice_makes_no_duplicates(tmp_path, settings):
    settings.BASE_DIR = tmp_path  # keep test reports out of the real reports folder
    call_command("import_pricelist", file=str(REAL))
    first = Variant.objects.count()
    call_command("import_pricelist", file=str(REAL))
    assert Variant.objects.count() == first
