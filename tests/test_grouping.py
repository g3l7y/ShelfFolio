from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse

from helpers import sf

from catalog.grouping import plan_groups, split_name
from catalog.importer import import_pricelist
from catalog.models import Category, Product, Variant
from dashboard.permissions import OWNER_GROUP

User = get_user_model()
STRONG = "Tr0ub4dor&3-horse-battery"  # test-only value


# ------------------------------------------------------------ split_name (no database needed)


def test_brand_in_brackets_becomes_brand_not_variant_text():
    s = split_name("BOND PAPER LONG (BONUS) #16")
    assert (s.brand, s.core, s.option) == ("BONUS", "BOND PAPER", "LONG #16")


def test_brand_word_is_taken_out_and_kept_separately():
    s = split_name("HBW BALLPEN 2000")
    assert (s.brand, s.core, s.option) == ("HBW", "BALLPEN", "2000")
    assert split_name("SCISSORS #5 (H.B.W.)").brand == "HBW"
    assert split_name("SPRING MAID COMB #17").brand == "SPRING MAID"


def test_two_brands_in_one_name_means_no_single_brand():
    assert split_name("POSTER PAINT HBW / MIGHTEE 30 ML").brand is None


def test_trailing_only_brand_is_not_a_brand_at_the_start():
    assert split_name("GLOBE BIG 32 CM").brand is None  # a globe, not the tape brand
    assert split_name("ELECTRICAL TAPE BLACK GLOBE").brand == "GLOBE"


def test_size_and_number_words_go_to_the_variant():
    s = split_name("RECORD BOOK JR. 150 PAGES")
    assert (s.core, s.option) == ("RECORD BOOK", "JR. 150 PAGES")


def test_first_word_colour_is_part_of_the_name():
    assert split_name("GREEN BOARD BIG").core == "GREEN BOARD"
    assert split_name("CARTOLINA WHITE").core == "CARTOLINA"


# ------------------------------------------------------------ plan_groups


def plan(*names, cat="C"):
    return plan_groups([(cat, n) for n in names])


def test_similar_names_merge_and_differences_become_variants():
    p = plan("CLASS RECORD LONG", "CLASS RECORD SHORT")
    assert p[("C", "CLASS RECORD LONG")] == ("CLASS RECORD", None, "LONG")
    assert p[("C", "CLASS RECORD SHORT")] == ("CLASS RECORD", None, "SHORT")


def test_distinctive_first_word_groups_products():
    p = plan("ACEITE ALCANFORADO", "ACEITE MANZANILLA (PLASTIC)")
    assert p[("C", "ACEITE ALCANFORADO")] == ("ACEITE", None, "ALCANFORADO")
    assert p[("C", "ACEITE MANZANILLA (PLASTIC)")][0] == "ACEITE"


def test_brand_only_names_group_under_the_brand():
    p = plan("BETET BIG 17 GRAMS", "BETET SMALL")
    assert p[("C", "BETET SMALL")] == ("BETET", "BETET", "SMALL")
    p = plan("ADVENTURER BAG W/ ZIPPER PLAIN", "ADVENTURER BAG W/ HANDLE-13 (CLIP)")
    assert {v[0] for v in p.values()} == {"ADVENTURER BAG"}
    assert {v[1] for v in p.values()} == {"ADVENTURER"}


def test_different_brands_stay_separate_products():
    p = plan("HBW BALLPEN 2000", "HBW BALLPEN 9801", "PILOT BALLPEN", "TITUS BALLPEN")
    assert p[("C", "HBW BALLPEN 2000")][0] == "HBW BALLPEN"
    assert p[("C", "HBW BALLPEN 9801")][0] == "HBW BALLPEN"
    assert p[("C", "PILOT BALLPEN")] == ("PILOT BALLPEN", "PILOT", "")  # alone: left as written
    assert p[("C", "TITUS BALLPEN")][1] == "TITUS"


def test_unrelated_names_are_left_exactly_as_written():
    p = plan("STAPLER DL #10", "TAPE MEASURE", "FUNNEL")
    assert p[("C", "FUNNEL")] == ("FUNNEL", None, "")
    assert p[("C", "TAPE MEASURE")] == ("TAPE MEASURE", None, "")


def test_shared_prefix_names_the_group():
    p = plan("ILLUSTRATION BOARD 1/2 (2 PLY)", "ILLUSTRATION BOARD CLASS A 1/4")
    assert {v[0] for v in p.values()} == {"ILLUSTRATION BOARD"}


def test_same_word_in_other_names_blocks_first_word_grouping():
    # PLASTIC is used inside other names, so "PLASTIC X" / "PLASTIC Y" are not forced together
    p = plan("PLASTIC FRUITS", "PLASTIC CHART", "COLORED PLASTIC CHART")
    assert p[("C", "PLASTIC FRUITS")][0] == "PLASTIC FRUITS"


# ------------------------------------------------------------ import + regroup

HEADER = (
    "Product\tPack Unit\tContents\tPrice per Pack (PHP)\tPieces per Pack\t"
    "Price per Piece (PHP)\tRetail Price per Piece (PHP)\tNotes"
)
SAMPLE = "\r\n".join(
    [
        HEADER,
        "PAPER (5 items)\t\t\t\t\t\t\t",
        "BOND PAPER LONG (BONUS) #16\t1 REAM\t500 SHEETS\t₱250.00\t500\t₱0.50\t₱1.00\t",
        "BOND PAPER SHORT (BONUS) #16\t1 REAM\t500 SHEETS\t₱230.00\t500\t₱0.46\t₱1.00\t",
        "BOND PAPER LONG (BONUS) #16\t1 CASE\t10 REAMS\t\t\t\t\tNo price on list",
        "ACEITE ALCANFORADO\t1 BTL\t\t₱40.00\t\t\t\t",
        "ACEITE MANZANILLA (PLASTIC)\t1 BTL\t\t₱45.00\t\t\t\t",
    ]
)


@pytest.fixture
def sample_file(tmp_path):
    path = tmp_path / "s.tsv"
    path.write_text(SAMPLE, encoding="utf-8")
    return path


@pytest.mark.django_db
def test_import_creates_merged_products_with_brand_and_variants(sample_file):
    import_pricelist(sample_file)
    bond = Product.objects.get(name="BONUS BOND PAPER")
    assert bond.brand == "BONUS" and bond.variants.count() == 3
    names = set(bond.variants.values_list("variant_name", flat=True))
    assert names == {"LONG #16", "SHORT #16"}
    aceite = Product.objects.get(name="ACEITE")
    assert aceite.brand is None
    assert set(aceite.variants.values_list("variant_name", flat=True)) == {
        "ALCANFORADO",
        "MANZANILLA (PLASTIC)",
    }
    assert Variant.objects.get(source_name="ACEITE ALCANFORADO").pack_price == Decimal("40.00")


@pytest.mark.django_db
def test_import_twice_creates_nothing_new_and_blank_price_stays_blank(sample_file):
    import_pricelist(sample_file)
    counts = (Product.objects.count(), Variant.objects.count())
    second = import_pricelist(sample_file)
    assert (Product.objects.count(), Variant.objects.count()) == counts
    assert second.variants_created == 0 and second.products_created == 0
    assert Variant.objects.get(pack_unit="1 CASE").pack_price is None


@pytest.mark.django_db
def test_regroup_moves_old_products_keeps_edits_and_is_repeatable():
    cat = Category.objects.create(name="PAPER", slug="paper")
    for name, price in (("CLASS RECORD LONG", "50.00"), ("CLASS RECORD SHORT", "40.00")):
        p = Product.objects.create(name=name, slug=name.lower().replace(" ", "-"), category=cat)
        Variant.objects.create(product=p, pack_unit="1 PC", pack_price=Decimal(price))
    edited = Variant.objects.get(product__name="CLASS RECORD SHORT")
    edited.pack_price = Decimal("41.00")  # the owner's own edit
    edited.save()
    # simulate old rows that have no source_name yet
    Variant.objects.update(source_name="")

    call_command("regroup_products")
    product = Product.objects.get()
    assert product.name == "CLASS RECORD" and product.variants.count() == 2
    assert Variant.objects.get(variant_name="SHORT").pack_price == Decimal("41.00")
    call_command("regroup_products")  # second run changes nothing
    assert Product.objects.count() == 1 and Variant.objects.count() == 2


@pytest.mark.django_db
def test_regroup_keeps_removed_products_hidden():
    cat = Category.objects.create(name="PAPER", slug="paper")
    for name in ("CLASS RECORD LONG", "CLASS RECORD SHORT"):
        p = Product.objects.create(name=name, slug=name.lower().replace(" ", "-"), category=cat)
        Variant.objects.create(product=p, pack_unit="1 PC", source_name=name)
    Product.objects.get(name="CLASS RECORD SHORT").soft_remove()
    call_command("regroup_products")
    hidden = Variant.objects.get(variant_name="SHORT")
    assert hidden.is_active is False and Variant.objects.get(variant_name="LONG").is_active


@pytest.mark.django_db
def test_regroup_dry_run_changes_nothing():
    cat = Category.objects.create(name="PAPER", slug="paper")
    for name in ("CLASS RECORD LONG", "CLASS RECORD SHORT"):
        p = Product.objects.create(name=name, slug=name.lower().replace(" ", "-"), category=cat)
        Variant.objects.create(product=p, source_name=name)
    call_command("regroup_products", "--dry-run")
    assert Product.objects.count() == 2


# ------------------------------------------------------------ storefront + owner


@pytest.fixture
def grouped(sample_file):
    import_pricelist(sample_file)


@pytest.mark.django_db
def test_search_finds_a_product_by_its_original_price_list_name(client, grouped):
    html = client.get(sf("shop") + "?q=alcanforado").content.decode()
    assert "ACEITE" in html
    html = client.get(sf("shop") + "?q=short+bond").content.decode()
    assert "BONUS BOND PAPER" in html


@pytest.mark.django_db
def test_brand_filter_on_storefront(client, grouped):
    html = client.get(sf("shop")).content.decode()
    assert 'name="brand"' in html and ">BONUS<" in html
    assert "ACEITE" not in client.get(sf("shop") + "?brand=BONUS").content.decode()


@pytest.mark.django_db
def test_product_page_shows_variant_names_and_choice(client, grouped):
    slug = Product.objects.get(name="ACEITE").slug
    html = client.get(sf("product_detail", slug)).content.decode()
    assert "ALCANFORADO" in html and "MANZANILLA (PLASTIC)" in html
    assert "Choose a Variant" in html and "All sizes" not in html


@pytest.mark.django_db
def test_owner_product_list_shows_brand_and_filters(client, grouped):
    user = User.objects.create_user("boss", password=STRONG)
    user.groups.add(Group.objects.get_or_create(name=OWNER_GROUP)[0])
    client.force_login(user)
    html = client.get(reverse("owner:products") + "?brand=BONUS").content.decode()
    assert "BONUS BOND PAPER" in html and "ACEITE" not in html


@pytest.mark.django_db
def test_create_owner_can_rename_the_login(settings):
    settings.OWNER_USERNAME, settings.OWNER_PASSWORD = "owner", STRONG
    call_command("create_owner")
    settings.OWNER_USERNAME, settings.OWNER_PASSWORD = "emel", STRONG + "-new"
    call_command("create_owner", rename_from="owner")
    assert not User.objects.filter(username="owner").exists()
    user = User.objects.get(username="emel")
    assert user.check_password(STRONG + "-new")
    assert user.groups.filter(name=OWNER_GROUP).exists()


@pytest.mark.django_db
def test_rename_refuses_unknown_or_weak(settings):
    settings.OWNER_USERNAME, settings.OWNER_PASSWORD = "emel", STRONG
    with pytest.raises(CommandError):
        call_command("create_owner", rename_from="ghost")
    settings.OWNER_USERNAME, settings.OWNER_PASSWORD = "owner", STRONG
    call_command("create_owner")
    settings.OWNER_USERNAME, settings.OWNER_PASSWORD = "emel", "short"
    with pytest.raises(CommandError):
        call_command("create_owner", rename_from="owner")
    assert User.objects.filter(username="owner").exists()


@pytest.mark.django_db
def test_category_fixes_move_an_item_and_survive_a_second_import(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "catalog.grouping.load_category_fixes", lambda: {"DORCO RAZOR": "HEALTH & BEAUTY"}
    )
    path = tmp_path / "f.tsv"
    path.write_text(
        "\r\n".join(
            [
                HEADER,
                "GLUE (1 items)\t\t\t\t\t\t\t",
                "DORCO RAZOR\t1 PACK\t5 PCS\t\u20b135.00\t5\t\u20b17.00\t\u20b17.00\t",
                "HEALTH & BEAUTY (1 items)\t\t\t\t\t\t\t",
                "COMB\t1 PC\t\t\u20b15.00\t\t\t\t",
            ]
        ),
        encoding="utf-8",
    )
    import_pricelist(path)
    assert Product.objects.get(name="DORCO RAZOR").category.name == "HEALTH & BEAUTY"
    import_pricelist(path)
    assert Product.objects.filter(name="DORCO RAZOR").count() == 1
    assert Variant.objects.count() == 2


def test_razor_gets_a_razor_picture_not_a_bottle():
    from catalog.illustrations import pick_icon

    assert pick_icon("DORCO RAZOR", "HEALTH & BEAUTY") == "razor"
    assert pick_icon("RUBBIE BLADE") == "razor"
    assert pick_icon("CUTTER BLADE BIG") == "scissors"


@pytest.mark.django_db
def test_category_rename_and_move_to_another_category(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "catalog.grouping.load_category_renames", lambda: {"CHARTS, TOYS & GAMES": "TOYS & GAMES"}
    )
    monkeypatch.setattr(
        "catalog.grouping.load_category_fixes", lambda: {"WALL CHART": "BOOKS & FORMS"}
    )
    path = tmp_path / "r.tsv"
    path.write_text(
        "\r\n".join(
            [
                HEADER,
                "BOOKS & FORMS (0 items)\t\t\t\t\t\t\t",
                "CHARTS, TOYS & GAMES (2 items)\t\t\t\t\t\t\t",
                "WALL CHART\t1 PC\t\t\u20b110.00\t\t\t\t",
                "YOYO\t1 PC\t\t\u20b15.00\t\t\t\t",
            ]
        ),
        encoding="utf-8",
    )
    stats = import_pricelist(path)
    assert Product.objects.get(name="WALL CHART").category.name == "BOOKS & FORMS"
    assert Product.objects.get(name="YOYO").category.name == "TOYS & GAMES"
    assert not Category.objects.filter(name="CHARTS, TOYS & GAMES").exists()
    assert stats.rows_read == 2
