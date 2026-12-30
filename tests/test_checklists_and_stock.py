"""Printable order checklist, combined picking list, the stock switches and the two stock lists."""

import json
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.urls import reverse
from helpers import sf

from catalog.models import Business, Category, Product, Variant
from dashboard.permissions import OWNER_GROUP
from orders.models import Order, OrderItem

pytestmark = pytest.mark.django_db
User = get_user_model()
JSON = {"HTTP_ACCEPT": "application/json"}


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()


@pytest.fixture
def shop():
    paper = Category.objects.create(name="PAPER", slug="paper", sort_order=1)
    pens = Category.objects.create(name="PENS", slug="pens", sort_order=2)
    bond = Product.objects.create(name="BOND PAPER", slug="bond-paper", category=paper)
    pen = Product.objects.create(name="BALLPEN", slug="ballpen", category=pens)
    return {
        "ream": Variant.objects.create(product=bond, pack_unit="1 REAM", pack_price=Decimal("100.00"), piece_price=Decimal("2.00")),
        "box": Variant.objects.create(product=bond, pack_unit="1 BOX", pack_price=Decimal("900.00")),
        "pen": Variant.objects.create(product=pen, pack_unit="12 PCS", pack_price=Decimal("60.00")),
    }


@pytest.fixture
def owner_client(client):
    group, _ = Group.objects.get_or_create(name=OWNER_GROUP)
    user = User.objects.create_user("boss", password="pw-12345-xyz")
    user.groups.add(group)
    client.force_login(user)
    return client


def place(client, variant, qty=2, **over):
    client.post(sf("cart_add"), {"variant": variant.pk, "mode": "pack", "qty": qty})
    data = {"name": "Ana Cruz", "phone": "0917 123 4567", "fulfilment": "pickup"}
    data.update(over)
    assert client.post(sf("checkout"), data).status_code == 302
    return Order.objects.order_by("-pk").first()


def doc_of(response):
    """The JSON the Save as image button draws from."""
    html = response.content.decode()
    start = html.index('id="doc-data" type="application/json">') + len('id="doc-data" type="application/json">')
    return json.loads(html[start:html.index("</script>", start)])


# ---------------------------------------------------------------- order checklist


def test_shopper_checklist_shows_order_items_totals_and_buttons(client, shop):
    order = place(client, shop["ream"])
    r = client.get(sf("order_print", order.token))
    html = r.content.decode()
    assert r.status_code == 200
    assert order.reference in html and "Ana Cruz" in html and "0917 123 4567" in html
    assert "BOND PAPER" in html and "₱200.00" in html
    assert 'id="pd-print"' in html and 'id="pd-image"' in html
    assert "no-store" in r["Cache-Control"] and r["X-Robots-Tag"] == "noindex, nofollow"
    doc = doc_of(r)
    assert doc["title"] == "Order Checklist" and doc["sections"][0]["rows"][0][1] == "2"
    assert ("Total to Pay", "₱200.00") in [tuple(t) for t in doc["totals"]]


def test_shopper_checklist_needs_the_private_link_and_the_right_store(client, shop):
    order = place(client, shop["ream"])
    assert client.get(sf("order_print", "wrong-token")).status_code == 404
    other = Business.objects.create(name="Other Shop", slug="other-shop", is_published=True)
    from django.urls import reverse as rev
    assert client.get(rev("storefront:order_print", args=[other.slug, order.token])).status_code == 404


def test_shopper_checklist_never_shows_a_price_the_owner_hid(client, shop):
    order = place(client, shop["ream"])
    OrderItem.objects.filter(order=order).update(price_shown=False)
    r = client.get(sf("order_print", order.token))
    assert "₱100.00" not in r.content.decode() and "₱200.00" not in r.content.decode()


def test_shopper_pages_link_to_the_checklist(client, shop):
    order = place(client, shop["ream"])
    link = sf("order_print", order.token)
    assert link in client.get(sf("order_detail", order.token)).content.decode()
    listing = client.post(sf("my_orders"), {"reference": order.reference, "phone": order.phone}).content.decode()
    assert sf("order_detail", order.token) in listing


def test_owner_checklist_and_scoping(owner_client, client, shop):
    order = place(client, shop["ream"])
    r = owner_client.get(reverse("owner:order_print", args=[order.pk]))
    assert r.status_code == 200 and order.reference in r.content.decode()
    assert reverse("owner:order_print", args=[order.pk]) in owner_client.get(reverse("owner:order_detail", args=[order.pk])).content.decode()
    # another business's owner cannot open it
    other = Business.objects.create(name="Other", slug="other", is_published=True)
    user2 = User.objects.create_user("other", password="pw-12345-xyz")
    user2.groups.add(Group.objects.get(name=OWNER_GROUP))
    other.owner = user2
    other.save()
    owner_client.force_login(user2)
    assert owner_client.get(reverse("owner:order_print", args=[order.pk])).status_code == 404


def test_checklist_pages_need_login(client, shop):
    order = place(client, shop["ream"])
    assert client.get(reverse("owner:order_print", args=[order.pk])).status_code == 302
    assert client.get(reverse("owner:orders_picking") + "?ids=1").status_code == 302
    assert client.get(reverse("owner:stock_in")).status_code == 302
    assert client.get(reverse("owner:stock_list", args=["in"])).status_code == 302
    assert client.post(reverse("owner:stock_set", args=[shop["ream"].pk]), {"in_stock": "0"}).status_code == 302
    shop["ream"].refresh_from_db()
    assert shop["ream"].in_stock


# ---------------------------------------------------------------- picking list


def test_picking_list_adds_up_the_same_item_across_orders(owner_client, client, shop):
    a = place(client, shop["ream"], qty=2)
    b = place(client, shop["ream"], qty=3, name="Ben Reyes")
    c = place(client, shop["pen"], qty=1, name="Cy Lim")
    url = reverse("owner:orders_picking") + f"?ids={a.pk}&ids={b.pk}&ids={c.pk}"
    r = owner_client.get(url)
    doc = doc_of(r)
    pick = doc["sections"][0]["rows"]
    ream = next(row for row in pick if row[2].startswith("BOND PAPER"))
    assert ream[1] == "5" and a.reference in ream[3] and b.reference in ream[3]
    assert len(pick) == 2  # bond paper (5) and ballpen (1)
    assert len(doc["sections"][1]["rows"]) == 3  # the three orders are listed
    assert "Ben Reyes" in r.content.decode()


def test_picking_list_only_includes_my_own_orders_and_needs_a_choice(owner_client, client, shop):
    a = place(client, shop["ream"])
    other = Business.objects.create(name="Other", slug="other", is_published=True)
    foreign = Order.objects.create(business=other, name="Zed", phone="09170000000", fulfilment="pickup")
    r = owner_client.get(reverse("owner:orders_picking") + f"?ids={a.pk},{foreign.pk}")
    assert "Zed" not in r.content.decode() and a.reference in r.content.decode()
    r = owner_client.get(reverse("owner:orders_picking"))
    assert r.status_code == 302  # nothing ticked: back to the Orders page with a message
    r = owner_client.get(reverse("owner:orders_picking") + f"?ids={foreign.pk}")
    assert r.status_code == 302


def test_orders_page_has_tick_boxes_and_picking_button(owner_client, client, shop):
    order = place(client, shop["ream"])
    html = owner_client.get(reverse("owner:orders")).content.decode()
    assert f'name="ids" value="{order.pk}"' in html and "Print List" in html


# ---------------------------------------------------------------- stock on the Products page


def test_products_page_filters_by_stock_status_and_has_the_in_stock_print_button(owner_client, shop):
    shop["pen"].in_stock = False
    shop["pen"].save()
    url = reverse("owner:products")
    html = owner_client.get(url).content.decode()
    assert "BOND PAPER" in html and "BALLPEN" in html
    assert reverse("owner:stock_list", args=["in"]) in html and "Print List" in html
    assert reverse("owner:stock_list", args=["out"]) not in html
    inn = owner_client.get(url + "?stock=in").content.decode()
    assert "BOND PAPER" in inn and "BALLPEN" not in inn
    out = owner_client.get(url + "?stock=out").content.decode()
    assert "BALLPEN" in out and "BOND PAPER" not in out


def test_existing_out_of_stock_page_has_the_print_button(owner_client, shop):
    shop["box"].in_stock = False
    shop["box"].save()
    html = owner_client.get(reverse("owner:out_of_stock")).content.decode()
    assert "1 BOX" in html and "Out of Stock" in html
    assert reverse("owner:to_buy", args=["out"]) in html


def test_menu_has_stocks_and_no_price_but_no_in_stock_item(owner_client):
    html = owner_client.get(reverse("owner:dashboard")).content.decode()
    assert reverse("owner:stocks") in html and reverse("owner:no_price") in html
    assert "/owner/stock/in/" not in html  # the In Stock page is gone from the menu
    assert "/owner/stock/out/" not in html  # no second Out of Stock page in the menu


def test_old_stock_addresses_go_to_products_filtered_to_in_stock(owner_client):
    products = reverse("owner:products")
    r = owner_client.get(reverse("owner:stock"))
    assert r.status_code == 302 and r["Location"] == products + "?stock=in"
    r = owner_client.get(reverse("owner:stock_in") + "?q=pen&category=pens&page=3")
    assert r.status_code == 302
    assert r["Location"].startswith(products + "?") and "stock=in" in r["Location"]
    assert "q=pen" in r["Location"] and "category=pens" in r["Location"] and "page" not in r["Location"]
    r = owner_client.get(reverse("owner:stock_out"))
    assert r.status_code == 302 and r["Location"] == reverse("owner:out_of_stock")


def test_a_tracked_quantity_of_zero_counts_as_out_of_stock(owner_client, shop):
    shop["pen"].stock_qty = 0
    shop["pen"].save()
    assert "12 PCS" in owner_client.get(reverse("owner:out_of_stock")).content.decode()
    url = reverse("owner:products")
    assert "BALLPEN" not in owner_client.get(url + "?stock=in").content.decode()
    assert "BALLPEN" in owner_client.get(url + "?stock=out").content.decode()


def test_toggle_saves_instantly_and_returns_counts(owner_client, shop):
    r = owner_client.post(reverse("owner:stock_set", args=[shop["ream"].pk]), {"in_stock": "0"}, **JSON)
    data = r.json()
    assert data["ok"] and data["out"] is True and data["counts"] == {"all": 3, "in": 2, "out": 1, "low": 0}
    assert "Out of Stock" in data["message"]
    shop["ream"].refresh_from_db()
    assert shop["ream"].in_stock is False
    r = owner_client.post(reverse("owner:stock_set", args=[shop["ream"].pk]), {"in_stock": "1"}, **JSON)
    assert r.json()["out"] is False and r.json()["counts"]["out"] == 0


def test_back_in_stock_clears_a_zero_quantity(owner_client, shop):
    shop["ream"].stock_qty = 0
    shop["ream"].save()
    r = owner_client.post(reverse("owner:stock_set", args=[shop["ream"].pk]), {"in_stock": "1"}, **JSON)
    shop["ream"].refresh_from_db()
    assert r.json()["out"] is False and shop["ream"].stock_qty is None and not shop["ream"].is_out_of_stock


def test_toggle_without_javascript_redirects_back_with_a_message(owner_client, shop):
    r = owner_client.post(reverse("owner:stock_set", args=[shop["ream"].pk]),
                          {"in_stock": "0", "next": reverse("owner:out_of_stock")})
    assert r.status_code == 302 and r["Location"] == reverse("owner:out_of_stock")
    r = owner_client.post(reverse("owner:stock_set", args=[shop["ream"].pk]),
                          {"in_stock": "1", "next": "https://evil.example/"})
    assert r["Location"] == reverse("owner:products")  # never an outside address


def test_toggle_needs_a_clear_choice_and_is_post_only(owner_client, shop):
    url = reverse("owner:stock_set", args=[shop["ream"].pk])
    assert owner_client.post(url, {"in_stock": "maybe"}, **JSON).status_code == 400
    assert owner_client.get(url).status_code == 405


def test_cannot_change_another_stores_stock(owner_client, shop):
    other = Business.objects.create(name="Other", slug="other", is_published=True)
    cat = Category.objects.create(business=other, name="X", slug="x")
    p = Product.objects.create(business=other, name="THING", slug="thing", category=cat)
    v = Variant.objects.create(product=p, pack_unit="1", pack_price=Decimal("5"))
    assert owner_client.post(reverse("owner:stock_set", args=[v.pk]), {"in_stock": "0"}, **JSON).status_code == 404
    v.refresh_from_db()
    assert v.in_stock


def test_mark_every_size_of_a_product_at_once(owner_client, shop):
    r = owner_client.post(reverse("owner:stock_set_product", args=[shop["ream"].product_id]), {"in_stock": "0"}, **JSON)
    data = r.json()
    assert {v["id"] for v in data["variants"]} == {shop["ream"].pk, shop["box"].pk}
    assert data["counts"] == {"all": 3, "in": 1, "out": 2, "low": 0}
    shop["pen"].refresh_from_db()
    assert shop["pen"].in_stock  # other products untouched


def test_removed_items_do_not_appear_in_the_editor_or_the_counts(owner_client, shop):
    shop["box"].is_active = False
    shop["box"].save()
    bond = shop["ream"].product_id
    assert "1 BOX" not in owner_client.get(reverse("owner:product_panel", args=[bond])).content.decode()
    row = owner_client.get(reverse("owner:product_row", args=[bond])).json()["row"]
    assert 'pp-num" data-label="Variants">1<' in row


# ---------------------------------------------------------------- the shop follows what the owner marks


def test_marking_out_of_stock_blocks_the_cart_and_marking_back_restores_it(owner_client, client, shop):
    client.post(sf("cart_add"), {"variant": shop["ream"].pk, "mode": "pack", "qty": 1})
    owner_client.post(reverse("owner:stock_set", args=[shop["ream"].pk]), {"in_stock": "0"}, **JSON)
    cart = client.get(sf("cart")).content.decode()
    assert "Out of stock. This item can't be checked out." in cart
    assert client.post(sf("cart_add"), {"variant": shop["ream"].pk, "mode": "pack", "qty": 1}).status_code in (200, 302)
    assert "Out of stock" in client.get(sf("product_detail", "bond-paper")).content.decode()
    assert client.get(sf("checkout")).status_code == 302  # nothing left to buy: sent back to the cart
    owner_client.post(reverse("owner:stock_set", args=[shop["ream"].pk]), {"in_stock": "1"}, **JSON)
    assert "can't be checked out" not in client.get(sf("cart")).content.decode()
    assert client.get(sf("checkout")).status_code == 200


# ---------------------------------------------------------------- stock lists


def test_stock_lists_are_separate_and_grouped_by_category(owner_client, shop):
    shop["box"].in_stock = False
    shop["box"].save()
    shop["pen"].in_stock = False
    shop["pen"].save()
    inn = owner_client.get(reverse("owner:stock_list", args=["in"]))
    out = owner_client.get(reverse("owner:stock_list", args=["out"]))
    d_in, d_out = doc_of(inn), doc_of(out)
    assert d_in["title"] == "In Stock List" and d_out["title"] == "Out of Stock List"
    assert [s["heading"] for s in d_in["sections"]] == ["PAPER (1)"]
    assert [s["heading"] for s in d_out["sections"]] == ["PAPER (1)", "PENS (1)"]
    assert dict(d_in["meta"])["Items"] == "1" and dict(d_out["meta"])["Items"] == "2"
    html_in, html_out = inn.content.decode(), out.content.decode()
    assert "1 REAM" in html_in and "1 BOX" not in html_in and "12 PCS" not in html_in
    assert "1 BOX" in html_out and "12 PCS" in html_out and "1 REAM" not in html_out
    assert "Emel James Store" in html_in and 'id="pd-print"' in html_in and 'id="pd-image"' in html_out
    assert owner_client.get(reverse("owner:stock_list", args=["maybe"])).status_code == 404


def test_products_page_links_only_to_the_in_stock_list(owner_client, shop):
    main = owner_client.get(reverse("owner:products")).content.decode().split("<main")[1]
    assert reverse("owner:stock_list", args=["in"]) in main
    assert reverse("owner:stock_list", args=["out"]) not in main
    assert "Back" in owner_client.get(reverse("owner:stock_list", args=["in"])).content.decode()


def test_products_page_is_in_the_menu(owner_client):
    assert reverse("owner:products") in owner_client.get(reverse("owner:dashboard")).content.decode()


# ---------------------------------------------------------------- editing the printed stock list

def _save(client, variant, field, value):
    return client.post(reverse("owner:stock_list_save"), {"variant": variant.pk, "field": field, "value": value})


def test_stock_list_shows_a_price_column_and_is_editable(owner_client, shop):
    r = owner_client.get(reverse("owner:stock_list", args=["in"]))
    html = r.content.decode()
    assert 'data-field="pack_price"' in html and 'contenteditable' in html and 'id="pd-add"' in html
    doc = doc_of(r)
    assert [c["label"] for c in doc["sections"][0]["columns"]] == ["Item", "Size or Pack", "Price"]
    rows = {row[0] + "|" + row[1]: row[2] for s in doc["sections"] for row in s["rows"]}
    assert rows["BOND PAPER|1 BOX"] == "₱900.00" and rows["BOND PAPER|1 REAM"] == "₱100.00\n₱2.00 each"
    shop["box"].pack_price = None
    shop["box"].save()
    rows = {row[0] + "|" + row[1]: row[2] for s in doc_of(owner_client.get(reverse("owner:stock_list", args=["in"])))["sections"] for row in s["rows"]}
    assert rows["BOND PAPER|1 BOX"] == ""  # no price: left blank


def test_editing_a_price_name_and_size_updates_the_real_product(owner_client, shop):
    ream = shop["ream"]
    r = _save(owner_client, ream, "pack_price", "₱1,250.50")
    assert r.status_code == 200 and r.json()["pack_price"] == "₱1,250.50"
    ream.refresh_from_db()
    assert ream.pack_price == Decimal("1250.50")
    assert _save(owner_client, ream, "piece_price", "").json()["piece_price"] == ""
    ream.refresh_from_db()
    assert ream.piece_price is None
    assert _save(owner_client, ream, "pack_price", "").json()["pack_price"] == ""
    ream.refresh_from_db()
    assert ream.pack_price is None  # cleared, never made up
    assert _save(owner_client, ream, "name", "  COPY   PAPER ").json()["name"] == "COPY PAPER"
    ream.refresh_from_db()
    assert ream.product.name == "COPY PAPER"
    assert Variant.objects.get(pk=shop["box"].pk).product.name == "COPY PAPER"  # a product's other sizes share the name
    r = _save(owner_client, ream, "size", "A4 - 1 RIM")
    assert r.json()["size"] == "A4 - 1 RIM"
    ream.refresh_from_db()
    assert (ream.variant_name, ream.pack_unit) == ("A4", "1 RIM")


def test_stock_list_edits_are_validated_and_private(owner_client, shop, client):
    ream = shop["ream"]
    assert _save(owner_client, ream, "pack_price", "abc").status_code == 400
    assert _save(owner_client, ream, "pack_price", "-5").status_code == 400
    assert _save(owner_client, ream, "pack_price", "12.345").status_code == 400
    assert _save(owner_client, ream, "pack_price", "nan").status_code == 400
    assert _save(owner_client, ream, "name", "  ").status_code == 400
    assert _save(owner_client, ream, "colour", "red").status_code == 400
    assert owner_client.post(reverse("owner:stock_list_save"), {"variant": "x", "field": "name", "value": "Z"}).status_code == 404
    ream.refresh_from_db()
    assert ream.pack_price == Decimal("100.00")
    clash = Product.objects.create(name="SPARE", slug="spare", category=ream.product.category)
    assert _save(owner_client, ream, "name", "SPARE").status_code == 400  # same name in the same category
    clash.delete()
    client.logout()
    assert client.post(reverse("owner:stock_list_save"), {"variant": ream.pk, "field": "name", "value": "X"}).status_code == 302


def test_add_product_from_the_stock_list(owner_client, shop):
    paper = shop["ream"].product.category
    r = owner_client.post(reverse("owner:stock_list_add"), {"category": paper.pk, "name": " Sticky  Notes ", "size": "1 PAD", "price": "35"})
    assert r.status_code == 200 and r.json()["ok"]
    p = Product.objects.get(name="Sticky Notes")
    v = p.variants.get()
    assert p.category == paper and p.is_active and v.pack_unit == "1 PAD" and v.pack_price == Decimal("35")
    assert "Sticky Notes" in owner_client.get(reverse("owner:stock_list", args=["in"])).content.decode()
    # no price is fine, a duplicate or empty name is not
    assert owner_client.post(reverse("owner:stock_list_add"), {"category": paper.pk, "name": "Plain Card"}).json()["ok"]
    assert Product.objects.get(name="Plain Card").variants.get().pack_price is None
    assert owner_client.post(reverse("owner:stock_list_add"), {"category": paper.pk, "name": "Sticky Notes"}).status_code == 400
    assert owner_client.post(reverse("owner:stock_list_add"), {"category": paper.pk, "name": ""}).status_code == 400
    assert owner_client.post(reverse("owner:stock_list_add"), {"category": 99999, "name": "Zed"}).status_code == 404
