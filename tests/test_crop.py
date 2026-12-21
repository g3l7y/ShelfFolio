"""Pictures are cropped to the shop card shape on upload, and the owner can adjust the crop."""

import io
import re
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from catalog.images import (
    CARD_RATIO,
    clean_crop,
    crop_box,
    crop_settings,
    original_name,
    set_product_image,
    set_variant_image,
)
from catalog.models import Category, Product, Variant

from test_variant_photos import STRONG, edit_body, owner_client, product  # noqa: F401


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"


def png(size, left="red", right="blue"):
    """A picture whose left half and right half differ, so we can tell what was kept."""
    img = Image.new("RGB", size, left)
    img.paste(right, (size[0] // 2, 0, size[0], size[1]))
    buffer = io.BytesIO()
    img.save(buffer, "PNG")
    return buffer.getvalue()


def upload(size=(1200, 600)):
    return SimpleUploadedFile("p.png", png(size), content_type="image/png")


def stored_size(field):
    with field.storage.open(field.name) as handle:
        return Image.open(handle).size


def test_card_ratio_matches_the_storefront_css():
    css = (Path(__file__).parent.parent / "static/css/storefront.css").read_text(encoding="utf-8")
    rule = re.search(r"\.sf-card-media\s*\{[^}]*aspect-ratio:\s*(\d+)\s*/\s*(\d+)", css)
    assert rule, "the card picture needs an aspect-ratio in storefront.css"
    assert (int(rule.group(1)), int(rule.group(2))) == CARD_RATIO


def test_auto_crop_is_a_centered_box_of_the_card_shape():
    assert crop_box((1200, 600), (1, 1)) == (300, 0, 900, 600)  # wide: trim the sides
    assert crop_box((600, 1200), (1, 1)) == (0, 300, 600, 900)  # tall: trim top and bottom
    assert crop_box((600, 600), (1, 1)) == (0, 0, 600, 600)  # already the right shape
    assert crop_box((1000, 1000), (4, 5)) == (100, 0, 900, 1000)


def test_zoom_and_position_move_and_shrink_the_box():
    assert crop_box((1200, 600), (1, 1), x=0, y=0) == (0, 0, 600, 600)
    assert crop_box((1200, 600), (1, 1), x=1, y=0) == (600, 0, 1200, 600)
    left, top, right, bottom = crop_box((1200, 600), (1, 1), x=0.5, y=0.5, zoom=2)
    assert (right - left, bottom - top) == (300, 300)
    assert 0 <= left and right <= 1200 and 0 <= top and bottom <= 600


@pytest.mark.parametrize(
    "x, y, zoom", [(-5, 9, 0), ("abc", None, "nan"), (float("inf"), 0.2, 99), (0.3, 0.4, 2)]
)
def test_bad_crop_settings_are_made_safe(x, y, zoom):
    cx, cy, cz = clean_crop(x, y, zoom)
    assert 0 <= cx <= 1 and 0 <= cy <= 1 and 1 <= cz <= 4
    left, top, right, bottom = crop_box((500, 700), CARD_RATIO, x, y, zoom)
    assert 0 <= left < right <= 500 and 0 <= top < bottom <= 700


def test_uploaded_product_picture_is_cropped_to_the_card_shape(owner_client):
    cat = Category.objects.create(name="PENS", slug="pens")
    response = owner_client.post(
        reverse("owner:product_add"),
        {"name": "WIDE PEN", "category": cat.pk, "brand": "", "description": "", "picture": upload()},
    )
    assert response.status_code == 302
    p = Product.objects.get(name="WIDE PEN")
    w, h = stored_size(p.image)
    assert w == h  # 1200x600 became square
    assert p.image.storage.exists(original_name(p.image.name))  # original kept for re-cropping
    assert stored_size(p.thumbnail)[0] == stored_size(p.thumbnail)[1]


def test_auto_crop_keeps_the_middle(product):
    data = io.BytesIO(png((1200, 600), "red", "blue"))
    set_product_image(product, Image.open(data), "uploaded")
    product.refresh_from_db()
    with product.image.storage.open(product.image.name) as handle:
        img = Image.open(handle).convert("RGB")
    # centered square of a red|blue picture is half red, half blue
    assert img.getpixel((10, 10))[0] > 200 and img.getpixel((img.width - 10, 10))[2] > 200


def test_adjusting_the_crop_moves_the_window(owner_client, product):
    set_product_image(product, Image.open(io.BytesIO(png((1200, 600)))), "uploaded")
    product.refresh_from_db()
    old = product.image.name
    url = reverse("owner:product_crop", args=[product.pk])
    assert owner_client.get(url).status_code == 200
    response = owner_client.post(url, {"x": "0", "y": "0.5", "zoom": "1"})
    assert response.status_code == 302
    product.refresh_from_db()
    assert product.image.name != old and not product.image.storage.exists(old)
    assert crop_settings(product.image) == (0.0, 0.5, 1.0)
    with product.image.storage.open(product.image.name) as handle:
        img = Image.open(handle).convert("RGB")
    assert img.getpixel((img.width - 10, 10))[0] > 200  # far left of the original: all red
    assert owner_client.get(url).context["x"] == 0.0  # the page remembers the last setting


def test_crop_survives_garbage_input(owner_client, product):
    url = reverse("owner:product_crop", args=[product.pk])
    assert owner_client.post(url, {"x": "zzz", "y": "-4", "zoom": "1e9"}).status_code == 302


def test_variant_crop_applies_to_all_its_pack_levels(owner_client, product):
    red = product.variants.get(variant_name="RED")
    case = Variant.objects.create(product=product, variant_name="RED", pack_unit="1 CASE", pack_price=99)
    for row in (red, case):
        set_variant_image(row, Image.open(io.BytesIO(png((1200, 600)))))
    response = owner_client.post(
        reverse("owner:variant_crop", args=[red.pk]), {"x": "1", "y": "0", "zoom": "2"}
    )
    assert response.status_code == 302
    for row in (red, case):
        row.refresh_from_db()
        assert crop_settings(row.image) == (1.0, 0.0, 2.0)
        w, h = stored_size(row.image)
        assert w == h
        with row.image.storage.open(row.image.name) as handle:
            assert Image.open(handle).convert("RGB").getpixel((5, 5))[2] > 200  # blue side


def test_variant_upload_through_the_form_is_cropped(owner_client, product):
    body = edit_body(product, **{"groups-1-picture": upload()})
    owner_client.post(reverse("owner:product_edit", args=[product.pk]), body)
    red = product.variants.get(variant_name="RED")
    w, h = stored_size(red.image)
    assert w == h


def test_crop_pages_without_a_picture_redirect_back(owner_client, product):
    blue = product.variants.get(variant_name="BLUE")  # has no picture of its own
    response = owner_client.get(reverse("owner:variant_crop", args=[blue.pk]))
    assert response.status_code == 302


def test_crop_page_needs_an_owner_login(client, product):
    assert client.get(reverse("owner:product_crop", args=[product.pk])).status_code in (302, 403)


def test_removing_a_picture_removes_its_original(product):
    from catalog.images import clear_product_image

    set_product_image(product, Image.open(io.BytesIO(png((800, 800)))), "uploaded")
    product.refresh_from_db()
    kept = original_name(product.image.name)
    assert product.image.storage.exists(kept)
    clear_product_image(product)
    assert not product.image.storage.exists(kept)
