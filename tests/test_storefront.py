import json
from decimal import Decimal

import pytest
from django.urls import reverse

from helpers import sf

from catalog.models import Business, Category, Product, Variant
from catalog.templatetags.shop_tags import peso

pytestmark = pytest.mark.django_db


def make_product(name, cat, **kwargs):
    slug = name.lower().replace(" ", "-")
    return Product.objects.create(name=name, slug=slug, category=cat, **kwargs)


def make_variant(product, unit="1 PC", price=None, **kwargs):
    return Variant.objects.create(product=product, pack_unit=unit, pack_price=price, **kwargs)


@pytest.fixture
def shop():
    paper = Category.objects.create(name="PAPER", slug="paper", sort_order=1)
    pens = Category.objects.create(name="PENS", slug="pens", sort_order=2)
    bond = make_product("BOND PAPER", paper)
    make_variant(
        bond, "1 REAM", Decimal("1050.00"), piece_price=Decimal("2.10"), contents="500 SHEETS"
    )
    make_variant(bond, "1 CASE", None, contents="10 REAMS", internal_note="SECRET NOTE")
    ballpen = make_product("HBW BALLPEN", pens, brand="HBW")
    make_variant(ballpen, "1 BOX", Decimal("50.00"))
    gone = make_product("OUT OF STOCK PENCIL", pens)
    make_variant(gone, "1 DOZ", Decimal("20.00"), in_stock=False)
    noprice = make_product("MYSTERY ITEM", pens)
    make_variant(noprice, "1 PC", None)
    return {"paper": paper, "pens": pens, "bond": bond, "ballpen": ballpen, "gone": gone}


def test_peso_filter_formats_and_blank():
    assert peso(Decimal("1050")) == "₱1,050.00"
    assert peso(None) == ""


def test_home_has_categories_search_and_featured(client, shop):
    html = client.get(sf("home")).content.decode()
    assert "PAPER" in html and "PENS" in html
    assert 'name="q"' in html
    assert "BOND PAPER" in html or "HBW BALLPEN" in html  # featured (random, priced, in stock)
    assert "MYSTERY ITEM" not in html  # featured needs a price
    assert "OUT OF STOCK PENCIL" not in html


def test_category_page_lists_only_that_category(client, shop):
    html = client.get(sf("category", "paper")).content.decode()
    assert "BOND PAPER" in html
    assert "HBW BALLPEN" not in html


def test_unknown_category_is_404(client, shop):
    assert client.get(sf("category", "nope")).status_code == 404


def test_card_shows_from_price_lowest_available(client, shop):
    html = client.get(sf("shop") + "?q=bond").content.decode()
    assert "from ₱2.10" in html  # the per-piece price is the lowest one a shopper can buy at


def test_from_price_ignores_per_piece_when_not_sold_per_piece(client, shop):
    shop["bond"].sell_retail = False
    shop["bond"].save()
    html = client.get(sf("shop") + "?q=bond").content.decode()
    assert "from ₱1,050.00" in html and "₱2.10" not in html


def test_from_price_ignores_hidden_per_piece_price(client, shop):
    shop["bond"].show_retail_price = False
    shop["bond"].save()
    html = client.get(sf("shop") + "?q=bond").content.decode()
    assert "from ₱1,050.00" in html


def test_product_without_price_shows_no_number(client, shop):
    html = client.get(sf("shop") + "?q=mystery").content.decode()
    assert "MYSTERY ITEM" in html
    assert "from" not in html.split("MYSTERY ITEM")[1].split("</a>")[0]


def test_out_of_stock_product_visible_and_marked(client, shop):
    html = client.get(sf("shop") + "?q=pencil").content.decode()
    assert "OUT OF STOCK PENCIL" in html and "Out of stock" in html


def test_in_stock_only_filter_hides_out_of_stock(client, shop):
    html = client.get(sf("shop") + "?in_stock=1").content.decode()
    assert "OUT OF STOCK PENCIL" not in html
    assert "BOND PAPER" in html


def test_search_matches_words_in_any_order_and_case(client, shop):
    html = client.get(sf("shop") + "?q=paper BOND").content.decode()
    assert "BOND PAPER" in html


def test_search_finds_brand(client, shop):
    assert "HBW BALLPEN" in client.get(sf("shop") + "?q=hbw").content.decode()


def test_search_tolerates_typos(client, shop):
    html = client.get(sf("shop") + "?q=ballpne").content.decode()
    assert "HBW BALLPEN" in html
    assert "close matches" in html
    html = client.get(sf("shop") + "?q=bnd+papr").content.decode()
    assert "BOND PAPER" in html


def test_search_with_no_match_says_so(client, shop):
    html = client.get(sf("shop") + "?q=zzzzqqqq").content.decode()
    assert "No Products Found" in html


def test_sort_price_low_to_high_and_back(client, shop):
    asc = client.get(sf("shop") + "?sort=price_asc").content.decode()
    assert asc.index("BOND PAPER") < asc.index("OUT OF STOCK PENCIL") < asc.index("HBW BALLPEN")
    assert asc.index("BOND PAPER") < asc.index("MYSTERY ITEM")  # no price goes last
    desc = client.get(sf("shop") + "?sort=price_desc").content.decode()
    assert desc.index("HBW BALLPEN") < desc.index("BOND PAPER")


def test_sort_name_a_to_z(client, shop):
    html = client.get(sf("shop") + "?sort=name").content.decode()
    assert html.index("BOND PAPER") < html.index("HBW BALLPEN") < html.index("MYSTERY ITEM")


def test_bad_sort_value_does_not_crash(client, shop):
    assert client.get(sf("shop") + "?sort=__evil__").status_code == 200


def test_pagination(client, shop):
    for i in range(30):
        make_variant(make_product(f"EXTRA ITEM {i:02d}", shop["paper"]), "1 PC", Decimal("1.00"))
    page1 = client.get(sf("shop")).content.decode()
    assert "Page 1 of 3" in page1
    assert "Page 1 of 2" in client.get(sf("shop") + "?per_page=24").content.decode()
    assert client.get(sf("shop") + "?page=2").status_code == 200
    assert client.get(sf("shop") + "?page=999").status_code == 200  # clamps, no error


def test_htmx_request_returns_only_results_fragment(client, shop):
    response = client.get(sf("shop") + "?q=bond", HTTP_HX_REQUEST="true")
    html = response.content.decode()
    assert "BOND PAPER" in html and "<html" not in html


def test_detail_page_lists_variants_and_hides_internal_note(client, shop):
    response = client.get(sf("product_detail", "bond-paper"))
    html = response.content.decode()
    assert "All sizes" not in html
    data = json.dumps(response.context["variant_data"], ensure_ascii=False)
    assert "1 REAM" in data and "1 CASE" in data
    assert "₱1,050.00" in data and "₱2.10" in data
    assert "SECRET NOTE" not in html


def test_detail_marks_out_of_stock_variant(client, shop):
    html = client.get(sf("product_detail", "out-of-stock-pencil")).content.decode()
    assert "Out of stock" in html


def test_piece_price_hidden_when_setting_off(client, shop):
    Business.objects.update(show_retail_price=False)
    response = client.get(sf("product_detail", "bond-paper"))
    data = json.dumps(response.context["variant_data"], ensure_ascii=False)
    assert "₱2.10" not in data
    assert "₱1,050.00" in data


def test_stock_qty_zero_counts_as_out_of_stock(client, shop):
    v = shop["ballpen"].variants.get()
    v.stock_qty = 0
    v.save()
    html = client.get(sf("shop") + "?q=ballpen&in_stock=1").content.decode()
    assert "HBW BALLPEN" not in html


def test_removed_product_hidden_everywhere(client, shop):
    shop["bond"].soft_remove()
    assert client.get(sf("product_detail", "bond-paper")).status_code == 404
    assert "BOND PAPER" not in client.get(sf("shop")).content.decode()


def test_removed_variant_hidden(client, shop):
    v = shop["bond"].variants.get(pack_unit="1 CASE")
    v.is_active = False
    v.save()
    html = client.get(sf("product_detail", "bond-paper")).content.decode()
    assert "1 CASE" not in html


def test_images_have_alt_text_and_lazy_loading(client, shop):
    html = client.get(sf("shop")).content.decode()
    assert 'alt="BOND PAPER"' in html and 'loading="lazy"' in html


def test_illustration_label_only_for_generated_images(client, shop):
    p = shop["bond"]
    p.image = "products/x.webp"
    p.image_kind = Product.ImageKind.GENERATED
    p.save()
    assert "Illustration" in client.get(sf("product_detail", p.slug)).content.decode()
    p.image_kind = Product.ImageKind.BRAND_SOURCED
    p.save()
    assert (
        "Illustration" not in client.get(sf("product_detail", p.slug)).content.decode()
    )


def test_retail_is_never_on_pages(client, shop):
    for url in (sf("home"), sf("shop"), sf("product_detail", "bond-paper")):
        assert "retail" not in client.get(url).content.decode().lower()


def test_multiple_categories_and_brands_filter_together(client, shop):
    acme = make_product("ACME PENCIL", shop["pens"], brand="ACME")
    make_variant(acme, "1 BOX", Decimal("30.00"))
    url = sf("shop")
    html = client.get(url + "?category=paper&category=pens").content.decode()
    assert "BOND PAPER" in html and "HBW BALLPEN" in html and "ACME PENCIL" in html
    html = client.get(url + "?category=pens&brand=HBW&brand=ACME").content.decode()
    assert "HBW BALLPEN" in html and "ACME PENCIL" in html and "BOND PAPER" not in html
    html = client.get(url + "?brand=ACME").content.decode()
    assert "ACME PENCIL" in html and "HBW BALLPEN" not in html
    # both drawers are checkbox lists
    assert 'type="checkbox" name="category"' in html and 'type="checkbox" name="brand"' in html
