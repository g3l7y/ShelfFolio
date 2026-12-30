"""The Products page: columns, stock filter, and editing every part of a product in place."""

import io
import re
from decimal import Decimal
from urllib.parse import quote

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from PIL import Image

from catalog.models import Business, Category, Product, Variant
from dashboard.forms import group_key
from dashboard.permissions import OWNER_GROUP

pytestmark = pytest.mark.django_db
User = get_user_model()
JSON = {"HTTP_ACCEPT": "application/json"}
KEY = group_key("LONG")


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"


@pytest.fixture
def owner_client(client):
    group, _ = Group.objects.get_or_create(name=OWNER_GROUP)
    user = User.objects.create_user("boss", password="pw-12345-xyz")
    user.groups.add(group)
    client.force_login(user)
    return client


@pytest.fixture
def shop():
    paper = Category.objects.create(name="PAPER", slug="paper", sort_order=1)
    pens = Category.objects.create(name="PENS", slug="pens", sort_order=2)
    bond = Product.objects.create(name="BOND PAPER", slug="bond-paper", category=paper)
    pen = Product.objects.create(name="BALLPEN", slug="ballpen", category=pens, brand="HBW")
    nothing = Product.objects.create(name="EMPTY ITEM", slug="empty-item", category=paper)
    return {
        "bond": bond, "pen": pen, "nothing": nothing, "paper": paper, "pens": pens,
        "ream": Variant.objects.create(product=bond, variant_name="LONG", pack_unit="1 REAM",
                                       pack_price=Decimal("100.00"), piece_price=Decimal("2.00")),
        "box": Variant.objects.create(product=bond, variant_name="LONG", pack_unit="1 BOX",
                                      pack_price=Decimal("900.00")),
        "short": Variant.objects.create(product=bond, variant_name="SHORT", pack_unit="1 REAM"),
        "ink": Variant.objects.create(product=pen, pack_unit="12 PCS", pack_price=Decimal("60.00")),
    }


def png(size=(600, 400), color="red"):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return SimpleUploadedFile("pic.png", buffer.getvalue(), content_type="image/png")


def row_html(client, product):
    return client.get(reverse("owner:product_row", args=[product.pk])).json()["row"]


def other_store_product():
    other = Business.objects.create(name="Other", slug="other", is_published=True)
    cat = Category.objects.create(business=other, name="X", slug="x")
    p = Product.objects.create(business=other, name="THING", slug="thing", category=cat)
    v = Variant.objects.create(product=p, pack_unit="1", pack_price=Decimal("5"))
    return p, v


# ---------------------------------------------------------------- the list


def test_list_shows_the_new_columns_price_range_and_stock_badges(owner_client, shop):
    shop["box"].in_stock = False
    shop["box"].save()
    html = owner_client.get(reverse("owner:products")).content.decode()
    for label in ("Product", "Category", "Variants", "Price", "Stock Status", "Picture"):
        assert f">{label}</th>" in html
    bond = row_html(owner_client, shop["bond"])
    assert "₱100.00" in bond and "₱900.00" in bond and ">to</span>" in bond  # price range
    assert "1 without a price" in bond  # the SHORT variant has no price yet
    assert "Mixed" in bond and "1 of 3 out" in bond
    pen = row_html(owner_client, shop["pen"])
    assert "₱60.00" in pen and "In Stock" in pen and "HBW" in pen
    empty = row_html(owner_client, shop["nothing"])  # no variants yet: nothing to price or stock
    assert "No price yet" not in empty and "Out of Stock" not in empty and "In Stock" not in empty
    assert 'aria-expanded="false"' in bond and "Edit" in bond  # the expand control


def test_stock_status_badge_out_of_stock_and_a_product_with_no_price(owner_client, shop):
    Variant.objects.filter(product=shop["pen"]).update(in_stock=False, pack_price=None)
    pen = row_html(owner_client, shop["pen"])
    assert "Out of Stock" in pen and "No price yet" in pen


def test_stock_filter_all_in_and_out(owner_client, shop):
    Variant.objects.filter(pk=shop["ink"].pk).update(in_stock=False)
    Variant.objects.filter(pk=shop["box"].pk).update(in_stock=False)  # BOND PAPER is Mixed
    url = reverse("owner:products")
    both = owner_client.get(url).content.decode()
    assert "BOND PAPER" in both and "BALLPEN" in both
    inn = owner_client.get(url + "?stock=in").content.decode()
    assert "BOND PAPER" in inn and "BALLPEN" not in inn  # a product with any size in stock
    out = owner_client.get(url + "?stock=out").content.decode()
    assert "BOND PAPER" in out and "BALLPEN" in out  # any size out (Mixed shows in both)
    assert "EMPTY ITEM" not in inn and "EMPTY ITEM" not in out  # no variants: neither
    assert owner_client.get(url + "?stock=nonsense").status_code == 200
    assert 'name="stock"' in both and "Stock Status" in both


def test_search_category_and_stock_filters_work_together_and_keep_paging(owner_client, shop):
    url = reverse("owner:products")
    html = owner_client.get(url + "?q=pen&category=pens&stock=in").content.decode()
    assert "BALLPEN" in html and "BOND PAPER" not in html
    for i in range(55):
        p = Product.objects.create(name=f"ITEM {i:02d}", slug=f"item-{i}", category=shop["paper"])
        Variant.objects.create(product=p, pack_unit="1", pack_price=Decimal("1.00"))
    page2 = owner_client.get(url + "?stock=in&page=2").content.decode()
    from html import unescape
    assert "Page 2 of 6" in page2 and "stock=in&page=1" in unescape(page2)
    assert "Showing 11–20 of" in page2


def test_list_query_count_does_not_grow_with_the_number_of_products(owner_client, shop):
    url = reverse("owner:products")
    owner_client.get(url)  # warm up
    with CaptureQueriesContext(connection) as few:
        owner_client.get(url)
    for i in range(40):
        p = Product.objects.create(name=f"MORE {i}", slug=f"more-{i}", category=shop["paper"])
        Variant.objects.create(product=p, pack_unit="1", pack_price=Decimal("3.00"))
        Variant.objects.create(product=p, pack_unit="2", in_stock=False)
    with CaptureQueriesContext(connection) as many:
        owner_client.get(url)
    assert len(many) == len(few)


def test_list_does_not_load_the_editors_until_a_row_is_opened(owner_client, shop):
    html = owner_client.get(reverse("owner:products")).content.decode()
    assert "pp-panel" not in html and "Save Details" not in html
    assert reverse("owner:product_panel", args=[shop["bond"].pk]) in html  # fetched on demand
    assert "js/products.js" in html and 'id="pp-confirm"' in html and "Keep several products open" in html


def test_without_javascript_a_product_can_be_opened_by_link(owner_client, shop):
    html = owner_client.get(reverse("owner:products") + f"?open={shop['bond'].pk}").content.decode()
    assert html.count("Save Details") == 1  # only the product that was asked for
    assert "Save Option" in html and "Save Variant" in html and "Add Variant" in html
    assert owner_client.get(reverse("owner:products") + "?open=abc").status_code == 200


# ---------------------------------------------------------------- the editor


def test_panel_has_details_picture_variants_and_stock_controls(owner_client, shop):
    html = owner_client.get(reverse("owner:product_panel", args=[shop["bond"].pk])).content.decode()
    for text in ("Product Details", "Save Details", "Picture", "Save Picture", "Variants and Prices", "Everything in this product",
                 "Save Variant", "Save Option", "Add Variant", "Remove Product", "Needs Review",
                 "Mark All Normal", "Mark All Low", "Mark All Out", "Per-piece Price", "Private Note"):
        assert text in html, text
    assert html.count('class="btn stk-norm') == 3 and html.count('class="btn stk-low') == 3 and html.count('class="btn stk-out') == 3
    assert reverse("owner:stock_set", args=[shop["ream"].pk]) in html
    assert reverse("owner:stock_set_product", args=[shop["bond"].pk]) in html
    assert reverse("owner:product_edit", args=[shop["bond"].pk]) in html  # the full editor stays reachable


def test_panel_ids_are_unique_so_two_products_can_be_open_together(owner_client, shop):
    a = owner_client.get(reverse("owner:product_panel", args=[shop["bond"].pk])).content.decode()
    b = owner_client.get(reverse("owner:product_panel", args=[shop["pen"].pk])).content.decode()
    ids_a, ids_b = set(re.findall(r'id="([^"]+)"', a)), set(re.findall(r'id="([^"]+)"', b))
    assert not ids_a & ids_b


def test_panel_shows_only_active_variants(owner_client, shop):
    shop["box"].is_active = False
    shop["box"].save()
    html = owner_client.get(reverse("owner:product_panel", args=[shop["bond"].pk])).content.decode()
    assert "1 BOX" not in html and "1 REAM" in html


# ---- details


def test_details_save_in_place_and_redraw_the_row(owner_client, shop):
    r = owner_client.post(reverse("owner:panel_details", args=[shop["pen"].pk]), {
        "name": "  GEL   PEN ", "category": shop["paper"].pk, "brand": "PILOT", "description": "Smooth ink.",
    }, **JSON)
    data = r.json()
    assert r.status_code == 200 and data["ok"] and "Saved" in data["message"]
    shop["pen"].refresh_from_db()
    assert (shop["pen"].name, shop["pen"].brand, shop["pen"].description) == ("GEL PEN", "PILOT", "Smooth ink.")
    assert shop["pen"].category_id == shop["paper"].pk
    assert data["parts"][0]["target"] == f"pp{shop['pen'].pk}-details"
    assert "&#10003; Saved" in data["parts"][0]["html"] or "✓ Saved" in data["parts"][0]["html"]
    assert "GEL PEN" in data["row"] and "PAPER" in data["row"]


def test_details_can_start_a_new_category(owner_client, shop):
    r = owner_client.post(reverse("owner:panel_details", args=[shop["pen"].pk]),
                          {"name": "BALLPEN", "category": "", "new_category": "WRITING"}, **JSON)
    assert r.json()["ok"]
    shop["pen"].refresh_from_db()
    assert shop["pen"].category.name == "WRITING" and shop["pen"].category.business_id == shop["pen"].business_id


def test_details_errors_come_back_beside_the_fields_and_change_nothing(owner_client, shop):
    r = owner_client.post(reverse("owner:panel_details", args=[shop["pen"].pk]),
                          {"name": "", "category": shop["pens"].pk}, **JSON)
    data = r.json()
    assert r.status_code == 422 and not data["ok"] and "row" not in data
    assert "This field is required" in data["parts"][0]["html"] and "Not saved" in data["parts"][0]["html"]
    shop["pen"].refresh_from_db()
    assert shop["pen"].name == "BALLPEN"
    # a name that another product in the same category already uses
    r = owner_client.post(reverse("owner:panel_details", args=[shop["nothing"].pk]),
                          {"name": "BOND PAPER", "category": shop["paper"].pk}, **JSON)
    assert r.status_code == 422
    shop["nothing"].refresh_from_db()
    assert shop["nothing"].name == "EMPTY ITEM"


def test_details_without_javascript_redirect_back_with_the_product_open(owner_client, shop):
    r = owner_client.post(reverse("owner:panel_details", args=[shop["pen"].pk]),
                          {"name": "NEW NAME", "category": shop["pens"].pk})
    assert r.status_code == 302 and r["Location"] == f"{reverse('owner:products')}?open={shop['pen'].pk}#pp-{shop['pen'].pk}"
    shop["pen"].refresh_from_db()
    assert shop["pen"].name == "NEW NAME"
    r = owner_client.post(reverse("owner:panel_details", args=[shop["pen"].pk]), {"name": "", "category": shop["pens"].pk})
    assert r.status_code == 302  # an error is shown as a message after the redirect


# ---- picture


def test_add_replace_and_remove_the_product_picture(owner_client, shop):
    url = reverse("owner:panel_picture", args=[shop["pen"].pk])
    r = owner_client.post(url, {"picture": png()}, **JSON)
    assert r.status_code == 200 and r.json()["ok"]
    shop["pen"].refresh_from_db()
    first = shop["pen"].image.name
    assert first and shop["pen"].image_kind == "uploaded" and shop["pen"].thumbnail
    assert shop["pen"].thumbnail.url in r.json()["row"]
    r = owner_client.post(url, {"picture": png(color="blue")}, **JSON)
    shop["pen"].refresh_from_db()
    assert r.json()["ok"] and shop["pen"].image.name != first
    r = owner_client.post(url, {"remove_picture": "on"}, **JSON)
    shop["pen"].refresh_from_db()
    assert r.json()["ok"] and shop["pen"].image_kind == "generated" and shop["pen"].image


def test_picture_problems_are_explained_and_nothing_changes(owner_client, shop):
    url = reverse("owner:panel_picture", args=[shop["pen"].pk])
    r = owner_client.post(url, {}, **JSON)
    assert r.status_code == 422 and "Choose a picture to upload first" in r.json()["parts"][0]["html"]
    bad = SimpleUploadedFile("evil.png", b"<script>alert(1)</script>", content_type="image/png")
    r = owner_client.post(url, {"picture": bad}, **JSON)
    assert r.status_code == 422 and "not a valid picture" in r.json()["parts"][0]["html"]
    shop["pen"].refresh_from_db()
    assert not shop["pen"].image


def test_the_crop_page_can_send_the_owner_back_to_the_products_page(owner_client, shop):
    owner_client.post(reverse("owner:panel_picture", args=[shop["pen"].pk]), {"picture": png()}, **JSON)
    back = f"{reverse('owner:products')}?open={shop['pen'].pk}#pp-{shop['pen'].pk}"
    crop = reverse("owner:product_crop", args=[shop["pen"].pk])
    panel = owner_client.get(reverse("owner:product_panel", args=[shop["pen"].pk])).content.decode()
    assert "Adjust Crop" in panel
    # a browser never sends the part after #, so a real link carries it percent-encoded
    r = owner_client.post(f"{crop}?next={quote(back, safe='')}", {"x": "0.4", "y": "0.5", "zoom": "1.5"})
    assert r.status_code == 302 and r["Location"] == back
    r = owner_client.post(f"{crop}?next=https://evil.example/", {"x": "0.5", "y": "0.5", "zoom": "1"})
    assert r["Location"] == reverse("owner:product_edit", args=[shop["pen"].pk])


# ---- options (Buy as)


def test_save_an_option_name_contents_price_review_and_note(owner_client, shop):
    url = reverse("owner:panel_option", args=[shop["ream"].pk])
    r = owner_client.post(url, {"v%d-pack_unit" % shop["ream"].pk: "1 BIG REAM",
                                "v%d-contents" % shop["ream"].pk: "500 SHEETS",
                                "v%d-pack_price" % shop["ream"].pk: "125.50",
                                "v%d-needs_review" % shop["ream"].pk: "on",
                                "v%d-internal_note" % shop["ream"].pk: "ask supplier"}, **JSON)
    data = r.json()
    assert r.status_code == 200 and data["ok"]
    shop["ream"].refresh_from_db()
    assert (shop["ream"].pack_unit, shop["ream"].contents, shop["ream"].pack_price) == ("1 BIG REAM", "500 SHEETS", Decimal("125.50"))
    assert shop["ream"].needs_review and shop["ream"].internal_note == "ask supplier"
    assert shop["ream"].in_stock and shop["ream"].variant_name == "LONG"  # untouched here
    assert data["parts"][0]["target"] == f"pp-opt-{shop['ream'].pk}"
    assert "1 to review" in data["row"]
    # unticking Needs Review clears the flag
    key = "v%d-" % shop["ream"].pk
    owner_client.post(url, {key + "pack_unit": "1 BIG REAM", key + "contents": "500 SHEETS", key + "pack_price": "125.50"}, **JSON)
    shop["ream"].refresh_from_db()
    assert not shop["ream"].needs_review


def test_option_price_zero_negative_or_a_clash_is_refused(owner_client, shop):
    key = "v%d-" % shop["ream"].pk
    url = reverse("owner:panel_option", args=[shop["ream"].pk])
    r = owner_client.post(url, {key + "pack_unit": "1 REAM", key + "pack_price": "0"}, **JSON)
    assert r.status_code == 422 and "above 0" in r.json()["parts"][0]["html"]
    r = owner_client.post(url, {key + "pack_unit": "1 BOX", key + "pack_price": "5"}, **JSON)  # LONG / 1 BOX exists
    assert r.status_code == 422 and "already has an option" in r.json()["parts"][0]["html"]
    shop["ream"].refresh_from_db()
    assert shop["ream"].pack_price == Decimal("100.00") and shop["ream"].pack_unit == "1 REAM"


def test_clearing_a_price_makes_it_no_price_yet(owner_client, shop):
    key = "v%d-" % shop["ink"].pk
    r = owner_client.post(reverse("owner:panel_option", args=[shop["ink"].pk]),
                          {key + "pack_unit": "12 PCS", key + "pack_price": ""}, **JSON)
    assert r.json()["ok"]
    shop["ink"].refresh_from_db()
    assert shop["ink"].pack_price is None and "No price yet" in r.json()["row"]
    assert shop["ink"] in Variant.objects.no_price()  # it now shows on the No Price Yet page


def test_add_an_option_to_an_existing_variant_it_shares_the_piece_price(owner_client, shop):
    url = reverse("owner:panel_add", args=[shop["bond"].pk])
    r = owner_client.post(url, {"which": "add%s" % KEY,
                                "add%s-variant_name" % KEY: "LONG",
                                "add%s-pack_unit" % KEY: "1 CASE",
                                "add%s-pack_price" % KEY: "4000"}, **JSON)
    assert r.status_code == 200 and r.json()["ok"]
    case = Variant.objects.get(product=shop["bond"], variant_name="LONG", pack_unit="1 CASE")
    assert case.pack_price == Decimal("4000.00") and case.piece_price == Decimal("2.00") and case.in_stock
    assert "1 CASE" in r.json()["parts"][0]["html"]
    assert r.json()["parts"][0]["target"] == f"pp{shop['bond'].pk}-variants"


def test_add_a_brand_new_variant_and_refuse_a_duplicate(owner_client, shop):
    url = reverse("owner:panel_add", args=[shop["pen"].pk])
    body = {"which": "new", "new-variant_name": "BLUE", "new-pack_unit": "1 BOX", "new-pack_price": "70"}
    r = owner_client.post(url, body, **JSON)
    assert r.json()["ok"]
    assert Variant.objects.filter(product=shop["pen"], variant_name="BLUE", pack_unit="1 BOX", pack_price=Decimal("70.00")).count() == 1
    r = owner_client.post(url, body, **JSON)
    assert r.status_code == 422 and "already has an option" in r.json()["parts"][0]["html"]
    assert Variant.objects.filter(product=shop["pen"], variant_name="BLUE").count() == 1


def test_add_refuses_an_unknown_form_name(owner_client, shop):
    r = owner_client.post(reverse("owner:panel_add", args=[shop["pen"].pk]), {"which": "../etc"}, **JSON)
    assert r.status_code == 404


# ---- whole variant


def test_variant_name_piece_price_and_picture_save_together(owner_client, shop):
    url = reverse("owner:panel_group", args=[shop["bond"].pk])
    r = owner_client.post(url, {"orig_name": "LONG", "variant_name": "LONG SIZE", "piece_price": "2.50",
                                "picture": png(color="green")}, **JSON)
    data = r.json()
    assert r.status_code == 200 and data["ok"]
    rows = Variant.objects.filter(product=shop["bond"], variant_name="LONG SIZE")
    assert rows.count() == 2 and not Variant.objects.filter(variant_name="LONG").exists()
    assert all(v.piece_price == Decimal("2.50") and v.image for v in rows)
    assert data["parts"][0]["target"].startswith(f"pp{shop['bond'].pk}-grp-")  # the whole variant is redrawn
    # saving again without a new name only redraws the variant's own form, and can remove the picture
    r = owner_client.post(url, {"orig_name": "LONG SIZE", "variant_name": "LONG SIZE", "piece_price": "", "remove_picture": "on"}, **JSON)
    assert r.json()["parts"][0]["target"].startswith(f"pp{shop['bond'].pk}-gf-")
    assert all(not v.image and v.piece_price is None for v in Variant.objects.filter(variant_name="LONG SIZE"))


def test_renaming_a_variant_to_one_that_exists_is_refused(owner_client, shop):
    r = owner_client.post(reverse("owner:panel_group", args=[shop["bond"].pk]),
                          {"orig_name": "LONG", "variant_name": "SHORT"}, **JSON)
    assert r.status_code == 422 and "already has a variant with that name" in r.json()["parts"][0]["html"]
    assert Variant.objects.filter(variant_name="LONG").count() == 2
    r = owner_client.post(reverse("owner:panel_group", args=[shop["bond"].pk]),
                          {"orig_name": "NOPE", "variant_name": "X"}, **JSON)
    assert r.status_code == 404


def test_mark_everything_reviewed(owner_client, shop):
    Variant.objects.filter(product=shop["bond"]).update(needs_review=True)
    Variant.objects.filter(pk=shop["ink"].pk).update(needs_review=True)
    panel = owner_client.get(reverse("owner:product_panel", args=[shop["bond"].pk])).content.decode()
    assert "Mark 3 Reviewed" in panel
    r = owner_client.post(reverse("owner:panel_reviewed", args=[shop["bond"].pk]), **JSON)
    assert r.json()["ok"] and "3 options marked as reviewed" in r.json()["message"]
    assert not Variant.objects.filter(product=shop["bond"], needs_review=True).exists()
    assert Variant.objects.get(pk=shop["ink"].pk).needs_review  # another product is untouched


# ---- stock inside the editor


def test_the_stock_switch_and_all_sizes_update_the_row_badge(owner_client, shop):
    r = owner_client.post(reverse("owner:stock_set", args=[shop["ream"].pk]), {"in_stock": "0"}, **JSON)
    assert r.json()["out"] is True
    bond = row_html(owner_client, shop["bond"])
    assert "Mixed" in bond and "1 of 3 out" in bond
    owner_client.post(reverse("owner:stock_set_product", args=[shop["bond"].pk]), {"in_stock": "0"}, **JSON)
    assert "Out of Stock" in row_html(owner_client, shop["bond"])
    owner_client.post(reverse("owner:stock_set_product", args=[shop["bond"].pk]), {"in_stock": "1"}, **JSON)
    assert "In Stock" in row_html(owner_client, shop["bond"])


# ---- removing


def test_remove_product_asks_first_then_hides_it_from_the_shop(owner_client, shop):
    url = reverse("owner:product_remove", args=[shop["pen"].pk])
    assert owner_client.get(url).status_code == 200  # the confirm page still exists (no-JavaScript path)
    r = owner_client.post(url, **JSON)
    assert r.json()["ok"] and "Removed list" in r.json()["message"]
    shop["pen"].refresh_from_db()
    assert not shop["pen"].is_active
    assert "BALLPEN" not in owner_client.get(reverse("owner:products")).content.decode()
    assert owner_client.get(reverse("owner:product_panel", args=[shop["pen"].pk])).status_code == 404


def test_remove_an_option_hides_just_that_option(owner_client, shop):
    r = owner_client.post(reverse("owner:variant_remove", args=[shop["box"].pk]), **JSON)
    assert r.json()["ok"]
    shop["box"].refresh_from_db()
    assert not shop["box"].is_active and Variant.objects.get(pk=shop["ream"].pk).is_active
    # without JavaScript it still redirects with a message
    r = owner_client.post(reverse("owner:variant_remove", args=[shop["ream"].pk]))
    assert r.status_code == 302


# ---------------------------------------------------------------- safety


def test_every_editor_address_needs_an_owner_login(client, shop):
    pk, vk = shop["bond"].pk, shop["ream"].pk
    for name, args in (("product_panel", [pk]), ("product_row", [pk])):
        assert client.get(reverse(f"owner:{name}", args=args)).status_code == 302
    for name, args in (("panel_details", [pk]), ("panel_picture", [pk]), ("panel_add", [pk]),
                       ("panel_group", [pk]), ("panel_reviewed", [pk]), ("panel_option", [vk])):
        assert client.post(reverse(f"owner:{name}", args=args), {"name": "x"}, **JSON).status_code == 302
    shop["bond"].refresh_from_db()
    assert shop["bond"].name == "BOND PAPER"


def test_the_editor_endpoints_only_accept_the_right_method(owner_client, shop):
    pk = shop["bond"].pk
    assert owner_client.post(reverse("owner:product_panel", args=[pk])).status_code == 405
    for name in ("panel_details", "panel_picture", "panel_add", "panel_group", "panel_reviewed"):
        assert owner_client.get(reverse(f"owner:{name}", args=[pk])).status_code == 405


def test_one_store_can_never_edit_another_stores_products(owner_client, shop):
    p, v = other_store_product()
    for name in ("product_panel", "product_row"):
        assert owner_client.get(reverse(f"owner:{name}", args=[p.pk])).status_code == 404
    for name in ("panel_details", "panel_picture", "panel_add", "panel_group", "panel_reviewed"):
        assert owner_client.post(reverse(f"owner:{name}", args=[p.pk]), {"name": "HACKED", "which": "new"}, **JSON).status_code == 404
    assert owner_client.post(reverse("owner:panel_option", args=[v.pk]), {"pack_unit": "x"}, **JSON).status_code == 404
    assert owner_client.post(reverse("owner:product_remove", args=[p.pk]), **JSON).status_code == 404
    p.refresh_from_db()
    assert p.name == "THING" and p.is_active
    # and a category from another store cannot be chosen
    other_cat = Category.objects.get(slug="x")
    r = owner_client.post(reverse("owner:panel_details", args=[shop["pen"].pk]), {"name": "BALLPEN", "category": other_cat.pk}, **JSON)
    assert r.status_code == 422


def test_user_text_in_the_editor_is_escaped(owner_client, shop):
    owner_client.post(reverse("owner:panel_details", args=[shop["pen"].pk]),
                      {"name": '<script>alert("x")</script>', "category": shop["pens"].pk}, **JSON)
    html = owner_client.get(reverse("owner:product_panel", args=[shop["pen"].pk])).content.decode()
    assert "<script>alert" not in html and "&lt;script&gt;" in html
    assert "<script>alert" not in owner_client.get(reverse("owner:products")).content.decode()


def test_editing_in_place_changes_what_the_shop_shows(owner_client, client, shop):
    from helpers import sf

    owner_client.post(reverse("owner:panel_details", args=[shop["ink"].product_id]),
                      {"name": "GEL PEN", "category": shop["pens"].pk, "description": "Smooth."}, **JSON)
    key = "v%d-" % shop["ink"].pk
    owner_client.post(reverse("owner:panel_option", args=[shop["ink"].pk]), {key + "pack_unit": "12 PCS", key + "pack_price": "77"}, **JSON)
    html = client.get(sf("product_detail", "ballpen")).content.decode()
    assert "GEL PEN" in html and "77.00" in html
