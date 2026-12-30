import csv
import io

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse
from helpers import sf
from PIL import Image

from catalog.illustrations import DRAWERS, pick_icon, render_illustration
from catalog.images import make_versions, open_checked, set_product_image, write_manifest
from catalog.models import Category, ImageRecord, Product, Variant
from dashboard.permissions import OWNER_GROUP

User = get_user_model()
STRONG = "Tr0ub4dor&3-horse-battery"  # test-only value


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"


def image_bytes(fmt="PNG", size=(900, 600), mode="RGB", color="red"):
    buffer = io.BytesIO()
    Image.new(mode, size, color).save(buffer, fmt)
    return buffer.getvalue()


def upload(name="pic.png", data=None, content_type="image/png"):
    return SimpleUploadedFile(name, data or image_bytes(), content_type=content_type)


@pytest.fixture
def product(db):
    cat = Category.objects.create(name="PENS, PENCILS & MARKERS", slug="pens")
    p = Product.objects.create(name="HBW BALLPEN", slug="hbw-ballpen", category=cat, brand="HBW")
    Variant.objects.create(product=p, variant_name="2000", pack_unit="1 BOX", source_name="x")
    return p


@pytest.fixture
def owner_client(client):
    user = User.objects.create_user("boss", password=STRONG)
    user.groups.add(Group.objects.get_or_create(name=OWNER_GROUP)[0])
    client.force_login(user)
    return client


# ------------------------------------------------------------ validation


def test_valid_picture_is_accepted():
    assert open_checked(upload()).size == (900, 600)


def test_text_file_pretending_to_be_a_picture_is_rejected():
    with pytest.raises(ValidationError):
        open_checked(upload("evil.png", b"<script>alert(1)</script>", "image/png"))


def test_gif_and_other_formats_are_rejected():
    with pytest.raises(ValidationError, match="JPG, PNG or WebP"):
        open_checked(upload("a.gif", image_bytes("GIF"), "image/gif"))


def test_oversized_file_is_rejected():
    big = SimpleUploadedFile("big.png", b"0" * (5 * 1024 * 1024 + 1), content_type="image/png")
    with pytest.raises(ValidationError, match="5 MB"):
        open_checked(big)


def test_tiny_picture_is_rejected():
    with pytest.raises(ValidationError, match="too small"):
        open_checked(upload("t.png", image_bytes(size=(40, 40))))


# ------------------------------------------------------------ processing


def test_pictures_are_resized_to_webp_with_thumbnail():
    main, thumb = make_versions(Image.new("RGB", (3000, 2000), "blue"))
    m, t = Image.open(io.BytesIO(main)), Image.open(io.BytesIO(thumb))
    assert m.format == "WEBP" and max(m.size) == 800
    assert t.format == "WEBP" and max(t.size) == 320


def test_transparent_png_keeps_transparent_background():
    img = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    main, _ = make_versions(img)
    assert Image.open(io.BytesIO(main)).convert("RGBA").getpixel((10, 10))[3] == 0


def test_wide_transparent_cutout_keeps_both_ends():
    img = Image.new("RGBA", (600, 300), (0, 0, 0, 0))
    for x in range(600):
        for y in range(140, 160):
            img.putpixel((x, y), (255, 0, 0, 255))
    main, _ = make_versions(img)
    result = Image.open(io.BytesIO(main)).convert("RGBA")
    assert result.getpixel((10, 300))[3] > 200
    assert result.getpixel((590, 300))[3] > 200
    assert result.getpixel((300, 10))[3] == 0


@pytest.mark.django_db
def test_set_product_image_records_source_and_replaces_old_files(product):
    img = Image.new("RGB", (500, 500), "green")
    set_product_image(product, img, "brand_sourced", "https://example.org/p", "CC0")
    first = product.image.name
    assert product.image_kind == "brand_sourced" and product.thumbnail
    set_product_image(product, img, "uploaded", license_note="mine")
    assert product.image.name != first
    assert not (product.image.storage.exists(first))
    assert ImageRecord.objects.filter(product=product).count() == 2


# ------------------------------------------------------------ illustrations


def test_every_icon_draws_and_names_map_to_sensible_icons():
    for drawer in DRAWERS.values():
        from PIL import ImageDraw

        img = Image.new("RGB", (1200, 1200), "white")
        drawer(ImageDraw.Draw(img), (50, 120, 200))
    assert pick_icon("HBW BALLPEN") == "pen"
    assert pick_icon("MASKING TAPE") == "tape"
    assert pick_icon("EVEREADY BATTERY") == "battery"
    assert pick_icon("SOMETHING ODD", "SEWING & NOTIONS") == "spool"
    assert pick_icon("SOMETHING ODD", "NOTHING") == "box"


def test_same_item_gives_the_same_picture():
    a, _ = render_illustration("RULER", "OFFICE")
    b, _ = render_illustration("RULER", "OFFICE")
    assert a.tobytes() == b.tobytes() and a.size == (800, 800)


@pytest.mark.django_db
def test_generate_illustrations_fills_gaps_but_never_replaces_real_pictures(product):
    other = Product.objects.create(name="RULER", slug="ruler", category=product.category)
    set_product_image(product, Image.new("RGB", (400, 400), "red"), "uploaded")
    kept = product.image.name
    call_command("generate_illustrations")
    product.refresh_from_db()
    other.refresh_from_db()
    assert product.image.name == kept and product.image_kind == "uploaded"
    assert other.image and other.image_kind == "generated"
    call_command("generate_illustrations")  # nothing left to do
    other.refresh_from_db()
    assert ImageRecord.objects.filter(product=other).count() == 1


@pytest.mark.django_db
def test_manifest_lists_source_license_and_date(product, tmp_path):
    set_product_image(
        product,
        Image.new("RGB", (400, 400), "red"),
        "brand_sourced",
        "https://example.org/x",
        "CC0",
    )
    path = tmp_path / "m.csv"
    write_manifest(path)
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig")))
    assert rows[0]["product"] == "HBW BALLPEN" and rows[0]["source_url"] == "https://example.org/x"
    assert rows[0]["license_or_permission"] == "CC0" and rows[0]["retrieved"]


@pytest.mark.django_db
def test_attach_image_command_needs_real_file_and_records_it(product, tmp_path):
    good = tmp_path / "ok.png"
    good.write_bytes(image_bytes())
    call_command(
        "attach_image",
        "hbw-ballpen",
        str(good),
        source_url="https://a.example",
        license="permission",
    )
    product.refresh_from_db()
    assert product.image_kind == "brand_sourced"
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"nope")
    with pytest.raises(CommandError):
        call_command("attach_image", "hbw-ballpen", str(bad), source_url="u", license="l")


# ------------------------------------------------------------ owner upload


@pytest.mark.django_db
def test_owner_can_upload_and_replace_a_picture(owner_client, product):
    url = reverse("owner:product_edit", args=[product.pk])
    data = {
        "name": product.name,
        "category": product.category_id,
        "brand": "HBW",
        "description": "",
        "picture": upload(),
        "variants-TOTAL_FORMS": 0,
        "variants-INITIAL_FORMS": 0,
        "variants-MIN_NUM_FORMS": 0,
        "variants-MAX_NUM_FORMS": 1000,
    }
    response = owner_client.post(url, data)
    assert response.status_code == 302
    product.refresh_from_db()
    assert product.image_kind == "uploaded" and product.thumbnail
    assert Image.open(product.image.path).format == "WEBP"


@pytest.mark.django_db
def test_owner_upload_of_a_bad_file_is_refused_with_a_message(owner_client, product):
    url = reverse("owner:product_edit", args=[product.pk])
    data = {
        "name": product.name,
        "category": product.category_id,
        "brand": "HBW",
        "description": "",
        "picture": upload("x.png", b"not an image"),
        "variants-TOTAL_FORMS": 0,
        "variants-INITIAL_FORMS": 0,
        "variants-MIN_NUM_FORMS": 0,
        "variants-MAX_NUM_FORMS": 1000,
    }
    response = owner_client.post(url, data)
    assert response.status_code == 200 and b"not a valid picture" in response.content
    product.refresh_from_db()
    assert not product.image


@pytest.mark.django_db
def test_remove_picture_falls_back_to_an_illustration(owner_client, product):
    set_product_image(product, Image.new("RGB", (400, 400), "red"), "uploaded")
    url = reverse("owner:product_edit", args=[product.pk])
    data = {
        "name": product.name,
        "category": product.category_id,
        "brand": "HBW",
        "description": "",
        "remove_picture": "on",
        "variants-TOTAL_FORMS": 0,
        "variants-INITIAL_FORMS": 0,
        "variants-MIN_NUM_FORMS": 0,
        "variants-MAX_NUM_FORMS": 1000,
    }
    owner_client.post(url, data)
    product.refresh_from_db()
    assert product.image and product.image_kind == "generated"


@pytest.mark.django_db
def test_customers_cannot_upload_pictures(client, product):
    url = reverse("owner:product_edit", args=[product.pk])
    assert client.post(url, {"picture": upload()}).status_code == 302  # sent to the login page
    product.refresh_from_db()
    assert not product.image


# ------------------------------------------------------------ storefront


@pytest.mark.django_db
def test_cards_have_alt_text_lazy_loading_and_illustration_label(client, product):
    call_command("generate_illustrations")
    html = client.get(sf("shop")).content.decode()
    assert 'alt="HBW BALLPEN"' in html and 'loading="lazy"' in html and "Illustration" in html
    assert "/thumbs/" in html


@pytest.mark.django_db
def test_uploaded_picture_has_no_illustration_label(client, product):
    set_product_image(product, Image.new("RGB", (400, 400), "red"), "uploaded")
    page = client.get(sf("product_detail", product.slug)).content.decode()
    assert 'alt="HBW BALLPEN"' in page and "Illustration" not in page
