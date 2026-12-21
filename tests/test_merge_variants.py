import pytest
from django.core.management import call_command

from catalog.models import Business, Category, Product, ProductRedirect, Variant


@pytest.fixture
def pads(db):
    cat = Category.objects.create(name="PAD PAPER", slug="pad-paper")
    out = []
    for name, brand, price in [("1/2 CROSSWISE PAD (EXCELLENT)", "EXCELLENT", 166), ("1/2 LENGTHWISE PAD", None, 170)]:
        p = Product.objects.create(name=name, slug=name.lower().replace(" ", "-").replace("/", "").replace("(", "").replace(")", ""), category=cat, brand=brand)
        Variant.objects.create(product=p, source_name=name, pack_unit="1 REAM", pack_price=price, stock_qty=5)
        out.append(p)
    return out


def test_merge_moves_variants_and_keeps_old_address(pads, tmp_path, client):
    merges = tmp_path / "m.txt"
    merges.write_text(
        "EXCELLENT PAD | EXCELLENT | 1/2 CROSSWISE PAD (EXCELLENT) => 1/2 Crosswise\n"
        "EXCELLENT PAD | EXCELLENT | 1/2 LENGTHWISE PAD => 1/2 Lengthwise\n",
        encoding="utf-8",
    )
    old_slug = pads[1].slug
    call_command("merge_variant_products", file=str(merges))  # dry run changes nothing
    assert Product.objects.count() == 2
    call_command("merge_variant_products", file=str(merges), apply=True)
    assert Product.objects.count() == 1
    product = Product.objects.get()
    assert product.name == "EXCELLENT PAD" and product.brand == "EXCELLENT"
    assert sorted(product.variants.values_list("variant_name", "pack_price", "stock_qty")) == [
        ("1/2 Crosswise", 166, 5),
        ("1/2 Lengthwise", 170, 5),
    ]
    assert ProductRedirect.objects.get(old_slug=old_slug).product == product
    resp = client.get(f"/shelffolio/{Business.default().slug}/product/{old_slug}/")
    assert resp.status_code == 301 and resp["Location"].endswith(f"/product/{product.slug}/")
    assert client.get(f"/shelffolio/{Business.default().slug}/product/{product.slug}/").status_code == 200
