from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.urls import reverse

from catalog.models import Category, Product, Variant
from dashboard.permissions import OWNER_GROUP
from orders.models import Order
from helpers import sf

pytestmark = pytest.mark.django_db


@pytest.fixture
def variant():
    category = Category.objects.create(name="Paper", slug="paper")
    product = Product.objects.create(name="Notebook", slug="notebook", category=category)
    return Variant.objects.create(product=product, pack_unit="Pack", pack_price=Decimal("100"),
                                  piece_price=Decimal("10"))


def add(client, variant, note="", **extra):
    return client.post(sf("cart_add"), {"variant": variant.pk, "mode": "pack", "qty": 1,
                                        "item_note": note, **extra})


@pytest.mark.parametrize("signed_in", [False, True])
def test_product_notes_survive_checkout(client, variant, signed_in):
    if signed_in:
        client.force_login(get_user_model().objects.create_user("shopper", password="test-password"))
    assert b'name="item_note"' in client.get(sf("product_detail", "notebook")).content
    assert add(client, variant, "Please use blue", buy_now="1").url == sf("checkout")
    add(client, variant, "Is green available?")
    cart_page = client.get(sf("cart")).content.decode()
    assert "Please use blue" in cart_page and "Is green available?" in cart_page
    assert "Please use blue" in client.get(sf("checkout")).content.decode()
    response = client.post(sf("checkout"), {"name": "Ana Cruz", "phone": "09171234567",
                                             "fulfilment": "pickup", "notes": "Call first"})
    assert response.status_code == 302
    order = Order.objects.get()
    assert set(order.items.values_list("shopper_note", flat=True)) == {"Please use blue", "Is green available?"}
    assert order.notes.get().body == "Call first"
    page = client.get(sf("order_detail", order.token)).content.decode()
    assert "Please use blue" in page and "Is green available?" in page


def test_note_survives_variant_change_and_removal(client, variant):
    add(client, variant, "Blue please")
    key = next(iter(client.session["cart"].values()))
    key = next(iter(key))
    client.post(sf("cart_update"), {"key": key, "qty": 2, "option": f"{variant.pk}:piece"})
    assert "Blue please" in client.get(sf("cart")).content.decode()
    key = next(iter(next(iter(client.session["cart"].values()))))
    client.post(sf("cart_update"), {"key": key, "remove": "1"})
    assert "Blue please" not in client.get(sf("cart")).content.decode()
    assert not next(iter(client.session["cart_notes"].values()))


def test_note_length_and_escaping(client, variant):
    add(client, variant, "x" * 1001)
    assert "Your Cart Is Empty" in client.get(sf("cart")).content.decode()
    add(client, variant, "<script>alert(1)</script>")
    page = client.get(sf("cart")).content.decode()
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


def test_owner_removes_product_from_print_list(client, variant):
    url = reverse("owner:stock_list_remove")
    assert client.post(url, {"product": variant.product_id}).status_code == 302
    user = get_user_model().objects.create_user("owner", password="test-password")
    user.groups.add(Group.objects.get_or_create(name=OWNER_GROUP)[0])
    client.force_login(user)
    page = client.get(reverse("owner:stock_list", args=["in"]))
    assert page.status_code == 200 and b'pd-remove' in page.content
    assert client.get(url).status_code == 405
    assert client.post(url, {"product": variant.product_id}).json()["ok"]
    variant.product.refresh_from_db()
    assert not variant.product.is_active
    assert client.get(sf("product_detail", "notebook")).status_code == 404
    variant.product.restore()
    assert client.get(sf("product_detail", "notebook")).status_code == 200
def test_owner_sees_product_note_and_printable_order(client, variant):
    add(client, variant, "Please send the blue cover")
    client.post(sf("checkout"), {"name": "Ana Cruz", "phone": "09171234567", "fulfilment": "pickup"})
    order = Order.objects.get()
    user = get_user_model().objects.create_user("owner", password="test-password")
    user.groups.add(Group.objects.get_or_create(name=OWNER_GROUP)[0])
    client.force_login(user)
    page = client.get(reverse("owner:order_detail", args=[order.pk]))
    assert page.status_code == 200 and b"Please send the blue cover" in page.content
    from orders.printdocs import order_doc
    assert "Please send the blue cover" in order_doc(order, order.business, for_owner=True)["sections"][0]["rows"][0][2]
