"""Optional picture per size (variant), and thumbnails in the owner product list."""

import io
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from helpers import sf
from PIL import Image

from catalog.images import set_product_image, set_variant_image
from catalog.models import Category, Product, Variant
from dashboard.permissions import OWNER_GROUP

User = get_user_model()
STRONG = "Tr0ub4dor&3-horse-battery"  # test-only value


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"


def png(size=(400, 400), color="red"):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


def upload(data=None, name="pic.png"):
    return SimpleUploadedFile(name, data or png(), content_type="image/png")


@pytest.fixture
def owner_client(client, db):
    user = User.objects.create_user("boss", password=STRONG)
    user.groups.add(Group.objects.get_or_create(name=OWNER_GROUP)[0])
    client.force_login(user)
    return client


@pytest.fixture
def product(db):
    cat = Category.objects.create(name="PENS", slug="pens")
    p = Product.objects.create(name="HBW BALLPEN", slug="hbw-ballpen", category=cat)
    set_product_image(p, Image.new("RGB", (500, 500), "green"), "uploaded")
    Variant.objects.create(product=p, variant_name="RED", pack_unit="1 BOX", pack_price=10)
    Variant.objects.create(product=p, variant_name="BLUE", pack_unit="1 BOX", pack_price=12)
    return p


def edit_body(product, **extra):
    variants = list(product.variants.order_by("pk"))
    body = {
        "name": product.name, "category": product.category_id, "brand": "", "description": "",
        "variants-TOTAL_FORMS": str(len(variants) + 1),
        "variants-INITIAL_FORMS": str(len(variants)),
        "variants-MIN_NUM_FORMS": "0", "variants-MAX_NUM_FORMS": "1000",
    }  # fmt: skip
    for i, v in enumerate(variants):
        body.update(
            {
                f"variants-{i}-id": v.pk, f"variants-{i}-product": product.pk,
                f"variants-{i}-variant_name": v.variant_name,
                f"variants-{i}-pack_unit": v.pack_unit, f"variants-{i}-contents": "",
                f"variants-{i}-pack_price": v.pack_price, f"variants-{i}-in_stock": "on",
            }
        )  # fmt: skip
    body[f"variants-{len(variants)}-product"] = product.pk
    # the Variants section: one card per variant name, in name order (BLUE, RED)
    names = sorted({v.variant_name for v in variants})
    body["groups-TOTAL_FORMS"] = str(len(names))
    body["groups-INITIAL_FORMS"] = str(len(names))
    body["groups-MIN_NUM_FORMS"] = "0"
    body["groups-MAX_NUM_FORMS"] = "1000"
    for i, n in enumerate(names):
        body[f"groups-{i}-orig_name"] = n
    body.update(extra)
    return body


def test_variant_picture_can_be_uploaded_and_only_that_variant_gets_it(owner_client, product):
    red = product.variants.get(variant_name="RED")
    thumb_before = product.thumbnail.name
    body = edit_body(product, **{"groups-1-picture": upload()})
    response = owner_client.post(reverse("owner:product_edit", args=[product.pk]), body)
    assert response.status_code == 302
    red.refresh_from_db()
    assert red.image and red.image.name.endswith(".webp")
    assert not product.variants.get(variant_name="BLUE").image
    product.refresh_from_db()
    assert product.thumbnail.name == thumb_before  # the product thumbnail is untouched


def test_bad_variant_picture_is_rejected(owner_client, product):
    bad = SimpleUploadedFile("x.png", b"not a picture", content_type="image/png")
    body = edit_body(product, **{"groups-1-picture": bad})
    response = owner_client.post(reverse("owner:product_edit", args=[product.pk]), body)
    assert response.status_code == 200
    assert not Variant.objects.filter(product=product).exclude(image="").exists()


def test_variant_picture_can_be_removed(owner_client, product):
    red = product.variants.get(variant_name="RED")
    set_variant_image(red, Image.new("RGB", (300, 300), "red"))
    red.refresh_from_db()
    assert red.image
    body = edit_body(product, **{"groups-1-remove_picture": "on"})
    owner_client.post(reverse("owner:product_edit", args=[product.pk]), body)
    red.refresh_from_db()
    assert not red.image


def test_display_image_falls_back_to_the_product_picture(product):
    red = product.variants.get(variant_name="RED")
    assert red.display_image.name == product.image.name
    set_variant_image(red, Image.new("RGB", (300, 300), "red"))
    red.refresh_from_db()
    assert red.display_image.name == red.image.name


def test_owner_product_list_shows_each_product_thumbnail(owner_client, product):
    html = owner_client.get(reverse("owner:products")).content.decode()
    assert product.thumbnail.url in html


def test_owner_edit_page_shows_picture_field_for_every_variant(owner_client, product):
    html = owner_client.get(reverse("owner:product_edit", args=[product.pk])).content.decode()
    assert html.count("Picture for This Variant") == 2  # RED and BLUE


def test_storefront_gives_the_variant_picture_and_none_for_other_sizes(client, product):
    red = product.variants.get(variant_name="RED")
    set_variant_image(red, Image.new("RGB", (300, 300), "red"))
    response = client.get(sf("product_detail", product.slug))
    assert response.status_code == 200
    data = response.context["variant_data"]
    blue = product.variants.get(variant_name="BLUE")
    assert data[str(red.pk)]["img"].endswith(".webp")
    assert data[str(blue.pk)]["img"] is None
    assert 'id="main-photo"' in response.content.decode()


def test_per_piece_price_is_one_per_variant_and_copied_to_its_pack_levels(owner_client, product):
    red_case = Variant.objects.create(
        product=product, variant_name="RED", pack_unit="1 CASE", pack_price=100
    )
    body = edit_body(product, **{"groups-1-piece_price": "1.25"})
    assert owner_client.post(reverse("owner:product_edit", args=[product.pk]), body).status_code == 302
    for v in product.variants.filter(variant_name="RED"):
        assert v.piece_price == Decimal("1.25")
    assert red_case.pk in [v.pk for v in product.variants.filter(piece_price=Decimal("1.25"))]
    assert product.variants.get(variant_name="BLUE").piece_price is None


def test_blank_per_piece_price_clears_it_for_the_variant(owner_client, product):
    product.variants.update(piece_price=2)
    body = edit_body(product, **{"groups-0-piece_price": "2", "groups-1-piece_price": ""})
    owner_client.post(reverse("owner:product_edit", args=[product.pk]), body)
    assert product.variants.get(variant_name="RED").piece_price is None
    assert product.variants.get(variant_name="BLUE").piece_price == 2


def test_edit_page_offers_an_add_option_button_for_each_variant(owner_client, product):
    html = owner_client.get(reverse("owner:product_edit", args=[product.pk])).content.decode()
    assert html.count("+ Add Option</strong>") == 2  # a collapsed chip for RED and BLUE
    assert html.count(">Add This Option</button>") == 2 and ">Add This Variant</button>" in html  # visible add buttons
    assert html.count("Option Name") >= 4  # two saved options + two add slots


def test_owner_can_add_a_buy_as_option_to_an_existing_variant(owner_client, product):
    n = product.variants.count()
    body = edit_body(product)
    body.update(
        {
            f"variants-{n}-variant_name": "RED",
            f"variants-{n}-pack_unit": "1 CASE",
            f"variants-{n}-pack_price": "100",
            f"variants-{n}-in_stock": "on",
        }
    )
    resp = owner_client.post(reverse("owner:product_edit", args=[product.pk]), body)
    assert resp.status_code == 302
    case = product.variants.get(pack_unit="1 CASE")
    assert case.variant_name == "RED" and case.pack_price == 100


def test_owner_can_rename_a_buy_as_option(owner_client, product):
    body = edit_body(product)
    red = product.variants.order_by("pk").first()
    body["variants-0-pack_unit"] = "1 PACK OF 12"
    owner_client.post(reverse("owner:product_edit", args=[product.pk]), body)
    red.refresh_from_db()
    assert red.pack_unit == "1 PACK OF 12"


def _opt_tags(html):
    import re

    return re.findall(r"<details[^>]*sf-opt[^>]*>", html)


def test_option_cards_are_accordion_rows_collapsed_by_default(owner_client, product):
    html = owner_client.get(reverse("owner:product_edit", args=[product.pk])).content.decode()
    tags = _opt_tags(html)
    saved = [t for t in tags if "sf-variant-new" not in t]
    assert saved and all(" open" not in t for t in saved)  # saved options and Per piece: collapsed
    new = [t for t in tags if "sf-variant-new" in t]
    assert len([t for t in new if " open" not in t]) == 3  # plus the collapsed first-option chip
    assert "<h2 class=\"h5 sf-section-h\"><span class=\"sf-num\">3</span> Add a New Variant" in html  # not collapsible
    assert "No price" in html  # one-line hint when a price is missing
    assert "h-100" not in "".join(tags)  # collapsed rows must not stretch to a neighbour's height
