from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.urls import reverse

from helpers import sf

from catalog.models import Business, Category, Product, Variant
from dashboard.permissions import OWNER_GROUP

pytestmark = pytest.mark.django_db
User = get_user_model()


@pytest.fixture
def item():
    cat = Category.objects.create(name="PAPER", slug="paper")
    p = Product.objects.create(name="BOND PAPER", slug="bond-paper", category=cat)
    v = Variant.objects.create(
        product=p, pack_unit="1 REAM", pack_price=Decimal("1050.00"), piece_price=Decimal("2.10")
    )
    return v


def add(client, v, **kw):
    data = {"variant": v.pk, "mode": "pack", "qty": 2, **kw}
    return client.post(sf("cart_add"), data)


def test_add_to_cart_and_totals(client, item):
    resp = add(client, item)
    assert resp.status_code == 302
    page = client.get(sf("cart")).content.decode()
    assert "BOND PAPER" in page and "₱2,100.00" in page


def test_buy_now_goes_to_checkout(client, item):
    resp = add(client, item, buy_now="1")
    assert resp.url == sf("checkout")
    assert "BOND PAPER" in client.get(sf("checkout")).content.decode()


def test_empty_checkout_redirects_to_cart(client):
    assert client.get(sf("checkout")).url == sf("cart")


def test_retail_mode_uses_piece_price(client, item):
    add(client, item, mode="piece", qty=10)
    assert "₱21.00" in client.get(sf("cart")).content.decode()


def test_not_selling_pack_blocks_add_and_hides_form_choice(client, item):
    Business.objects.filter(pk=item.product.business_id).update(sell_pack=False)
    add(client, item)
    assert "BOND PAPER" not in client.get(sf("cart")).content.decode()
    detail = client.get(sf("product_detail", "bond-paper")).content.decode()
    assert 'value="pack"' not in detail and 'value="piece"' in detail


def test_not_selling_retail_blocks_piece(client, item):
    Business.objects.filter(pk=item.product.business_id).update(sell_retail=False)
    add(client, item, mode="piece")
    assert "BOND PAPER" not in client.get(sf("cart")).content.decode()


def test_nothing_sold_hides_buy_form(client, item):
    Business.objects.filter(pk=item.product.business_id).update(sell_pack=False, sell_retail=False)
    detail = client.get(sf("product_detail", "bond-paper")).content.decode()
    assert "buy-form" not in detail


def test_cannot_buy_out_of_stock_or_unpriced(client, item):
    item.in_stock = False
    item.save()
    add(client, item)
    other = Variant.objects.create(product=item.product, pack_unit="1 CASE")
    add(client, other)
    assert "BOND PAPER" not in client.get(sf("cart")).content.decode()


def test_bad_quantity_is_rejected(client, item):
    add(client, item, qty="abc")
    add(client, item, qty="0")
    assert "BOND PAPER" not in client.get(sf("cart")).content.decode()


def test_cart_update_and_remove(client, item):
    add(client, item)
    key = f"{item.pk}:pack"
    client.post(sf("cart_update"), {"key": key, "qty": 5})
    assert "₱5,250.00" in client.get(sf("cart")).content.decode()
    client.post(sf("cart_update"), {"key": key, "remove": "1"})
    assert "Your Cart Is Empty" in client.get(sf("cart")).content.decode()


def test_hiding_pack_price_removes_it_everywhere(client, item):
    Business.objects.filter(pk=item.product.business_id).update(show_pack_price=False)
    for url in (sf("shop"), sf("product_detail", "bond-paper")):
        assert "1,050" not in client.get(url).content.decode()
    add(client, item)
    cart_page = client.get(sf("cart")).content.decode()
    assert "1,050" not in cart_page and "2,100" not in cart_page
    assert "BOND PAPER" in cart_page  # still sellable


def test_hiding_retail_price_removes_it(client, item):
    Business.objects.filter(pk=item.product.business_id).update(show_retail_price=False)
    detail = client.get(sf("product_detail", "bond-paper")).content.decode()
    assert "2.10" not in detail and "1,050" in detail


def test_owner_can_change_options(client, item):
    user = User.objects.create_user("boss", password="Tr0ub4dor&3-horse-battery")
    user.groups.add(Group.objects.get_or_create(name=OWNER_GROUP)[0])
    client.force_login(user)
    url = reverse("owner:account_preferences")
    assert client.get(url).status_code == 200
    # unchecked boxes are simply absent from the POST
    client.post(url, {"show_pack_price": "on", "sell_pack": "on", "allow_pickup": "on", "allow_delivery": "on",
                      "local_areas": "Dasmariñas City", "local_fee": "0", "local_estimate": "x",
                      "outside_estimate": "y", "pickup_estimate": "z", "pickup_address": "12 Rizal St",
                      "pickup_hours": "9 to 6"})
    b = Business.default()
    b.refresh_from_db()
    assert (b.show_pack_price, b.show_retail_price, b.sell_pack, b.sell_retail) == (
        True, False, True, False,
    )


def test_customer_cannot_open_owner_options(client):
    client.force_login(User.objects.create_user("shopper", password="Tr0ub4dor&3-horse-battery"))
    assert client.get(reverse("owner:account_preferences")).status_code == 403


# ---- per-product overrides ----


def set_product(item, **kw):
    Product.objects.filter(pk=item.product_id).update(**kw)


def test_product_override_stops_selling_even_if_store_sells(client, item):
    set_product(item, sell_pack=False)
    add(client, item)
    assert "BOND PAPER" not in client.get(sf("cart")).content.decode()
    add(client, item, mode="piece")
    assert "BOND PAPER" in client.get(sf("cart")).content.decode()


def test_product_override_sells_even_if_store_does_not(client, item):
    Business.objects.filter(pk=item.product.business_id).update(sell_pack=False)
    set_product(item, sell_pack=True)
    add(client, item)
    assert "BOND PAPER" in client.get(sf("cart")).content.decode()


def test_product_override_hides_pack_price_only_on_that_product(client, item):
    other = Product.objects.create(name="OTHER ITEM", slug="other-item", category=item.product.category)
    Variant.objects.create(product=other, pack_unit="1 BOX", pack_price=Decimal("77.00"))
    set_product(item, show_pack_price=False)
    detail = client.get(sf("product_detail", "bond-paper")).content.decode()
    assert "1,050" not in detail
    assert "77.00" in client.get(sf("product_detail", "other-item")).content.decode()
    listing = client.get(sf("shop")).content.decode()
    assert "1,050" not in listing and "77.00" in listing


def test_product_override_shows_price_when_store_hides(client, item):
    Business.objects.filter(pk=item.product.business_id).update(show_pack_price=False)
    set_product(item, show_pack_price=True)
    assert "1,050" in client.get(sf("product_detail", "bond-paper")).content.decode()
    add(client, item)
    assert "2,100" in client.get(sf("cart")).content.decode()


def test_owner_edits_product_options(client, item):
    user = User.objects.create_user("boss", password="Tr0ub4dor&3-horse-battery")
    user.groups.add(Group.objects.get_or_create(name=OWNER_GROUP)[0])
    client.force_login(user)
    url = reverse("owner:product_edit", args=[item.product.pk])
    page = client.get(url).content.decode()
    assert "Use store setting" in page
    data = {
        "name": "BOND PAPER", "category": item.product.category_id, "brand": "", "description": "",
        "show_pack_price": "false", "show_retail_price": "unknown", "sell_pack": "true",
        "sell_retail": "false",
    }
    from django.test import Client  # noqa: F401  (formset data is added below)
    resp = client.get(url)
    formset = resp.context["formset"]
    data.update(_formset_data(formset))
    resp = client.post(url, data)
    assert resp.status_code == 302, getattr(resp, "context", None) and resp.context["form"].errors
    item.product.refresh_from_db()
    assert (
        item.product.show_pack_price, item.product.show_retail_price,
        item.product.sell_pack, item.product.sell_retail,
    ) == (False, None, True, False)


def _formset_data(formset):
    data = {}
    mf = formset.management_form
    for k, v in mf.initial.items():
        data[f"{formset.prefix}-{k}"] = v
    for f in formset.forms:
        for name, field in f.fields.items():
            val = f[name].value()
            if val is None or name in ("image", "remove_image"):
                continue
            if val is False:
                continue
            data[f.add_prefix(name)] = val
    return data


@pytest.fixture
def two_sizes(item):
    other = Variant.objects.create(
        product=item.product, pack_unit="1 BOX", pack_price=Decimal("300.00"),
        piece_price=Decimal("3.00"),
    )
    return item, other


def test_cart_shows_other_options_with_their_own_prices(client, two_sizes):
    item, other = two_sizes
    add(client, item)
    page = client.get(sf("cart")).content.decode()
    assert 'name="option"' in page and "1 BOX" in page and "₱300.00" in page


def test_change_cart_option_updates_price_for_guest(client, two_sizes):
    item, other = two_sizes
    add(client, item)
    key = f"{item.pk}:pack"
    resp = client.post(sf("cart_update"), {"key": key, "qty": 2, "option": f"{other.pk}:pack"})
    assert resp.status_code == 302
    page = client.get(sf("cart")).content.decode()
    assert "₱600.00" in page and "₱2,100.00" not in page


def test_change_cart_option_merges_with_existing_line(client, two_sizes):
    item, other = two_sizes
    add(client, item, qty=2)
    add(client, other, qty=3)
    client.post(sf("cart_update"), {"key": f"{item.pk}:pack", "qty": 2, "option": f"{other.pk}:pack"})
    page = client.get(sf("cart")).content.decode()
    assert "₱1,500.00" in page  # 5 x 300
    assert page.count('class="sf-cart-line"') == 1


def test_change_cart_option_rejects_other_product(client, two_sizes):
    item, _ = two_sizes
    cat = Category.objects.get(slug="paper")
    stranger = Variant.objects.create(
        product=Product.objects.create(name="PEN", slug="pen", category=cat),
        pack_unit="1 DOZ", pack_price=Decimal("50.00"),
    )
    add(client, item)
    client.post(sf("cart_update"), {"key": f"{item.pk}:pack", "qty": 2, "option": f"{stranger.pk}:pack"})
    page = client.get(sf("cart")).content.decode()
    assert "BOND PAPER" in page and "₱2,100.00" in page


def test_added_message_is_a_toast_and_footer_link_is_bold(client, item):
    resp = client.post(sf("cart_add"), {"variant": item.pk, "mode": "pack", "qty": 1}, follow=True)
    html = resp.content.decode()
    assert 'class="sf-toast sf-toast-success"' in html and "Dismiss message" in html
    assert "<strong>Visit" in html


def test_out_of_stock_line_stays_but_is_greyed_and_not_checked_out(client, two_sizes):
    item, other = two_sizes
    add(client, item, qty=1)
    add(client, other, qty=1)
    other.in_stock = False
    other.save()
    page = client.get(sf("cart")).content.decode()
    assert "is-unavailable" in page and "can&#x27;t be checked out" in page.replace("'", "&#x27;")
    assert "₱1,050.00" in page and "₱300.00" not in page.split("Order Summary")[1]
    assert "Out-of-stock items are not included" in page
    # checkout only sees the item that is still in stock
    co = client.get(sf("checkout")).content.decode()
    assert "1 REAM" in co and "1 BOX" not in co


def test_only_out_of_stock_items_disables_checkout(client, item):
    add(client, item)
    item.in_stock = False
    item.save()
    page = client.get(sf("cart")).content.decode()
    assert "disabled>Check Out" in page
    resp = client.get(sf("checkout"))
    assert resp.status_code == 302 and resp.url == sf("cart")


def test_remove_selected_needs_post_and_removes_only_those(client, two_sizes):
    item, other = two_sizes
    add(client, item)
    add(client, other)
    assert client.get(sf("cart_remove_selected")).status_code == 405
    client.post(sf("cart_remove_selected"), {"keys": [f"{item.pk}:pack"]})
    page = client.get(sf("cart")).content.decode()
    assert "1 BOX" in page and page.count('class="sf-cart-line"') == 1


def test_cart_page_has_trash_checkbox_and_no_update_button(client, item):
    add(client, item)
    page = client.get(sf("cart")).content.decode()
    assert "class=\"sf-trash\"" in page and "sf-select-all" in page and "<span>DELETE</span>" in page
    assert ">Update<" not in page and ">Remove<" not in page


def test_footer_phone_and_email_are_icon_links(client, item):
    from catalog.models import Business

    Business.objects.filter(slug="emel-james-store").update(contact_number="0917 392 7655", email="shop@example.com")
    html = client.get(sf("home")).content.decode()
    assert 'href="tel:09173927655"' in html and 'href="mailto:shop@example.com"' in html
    assert 'aria-label="Phone"' in html and 'aria-label="Email"' in html
    footer = html.split("<footer", 1)[1].split("</footer>", 1)[0]
    assert ">Call<" not in footer and "Phone:" not in footer and "Email:" not in footer
