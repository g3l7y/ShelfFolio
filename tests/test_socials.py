"""Pasted social links: the site spots the platform, shows its icon, and a tap just opens the profile."""

from decimal import Decimal

import pytest
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.urls import reverse
from helpers import PW, make_shopper, sf

from accounts import socials
from catalog.models import Business, Category, Customer, Product, Variant
from orders.models import Order
from tests.test_shelffolio import make_business

pytestmark = pytest.mark.django_db


@pytest.fixture
def store(db):
    return Business.default()


@pytest.fixture
def item(db):
    cat = Category.objects.create(name="PAPER", slug="paper")
    p = Product.objects.create(name="BOND PAPER", slug="bond-paper", category=cat)
    return Variant.objects.create(product=p, pack_unit="1 REAM", pack_price=Decimal("100.00"), piece_price=Decimal("2.00"))


@pytest.fixture
def owner_client(client, store):
    user = get_user_model().objects.create_user("boss", password="pw-12345-xyz")
    user.groups.add(Group.objects.get_or_create(name="Owner")[0])
    client.force_login(user)
    return client


@pytest.mark.parametrize("typed,platform,tidy", [
    ("https://www.facebook.com/share/1AbC/?mibextid=x", "facebook", "https://www.facebook.com/share/1AbC/"),
    ("m.facebook.com/ana.cruz", "facebook", "https://www.facebook.com/ana.cruz"),
    ("instagram.com/ana_cruz?igsh=abc", "instagram", "https://www.instagram.com/ana_cruz"),
    ("https://twitter.com/ana", "x", "https://twitter.com/ana"),
    ("x.com/ana", "x", "https://x.com/ana"),
    ("tiktok.com/@ana", "tiktok", "https://www.tiktok.com/@ana"),
    ("https://youtu.be/xyz?si=1", "youtube", "https://youtu.be/xyz"),
    ("https://t.me/ana", "telegram", "https://t.me/ana"),
    ("m.me/ana.cruz", "messenger", "https://m.me/ana.cruz"),
    ("https://wa.me/639171234567", "whatsapp", "https://wa.me/639171234567"),
    ("https://shopee.ph/mystore", "shopee", "https://shopee.ph/mystore"),
    ("mystore.com/about", "website", "https://mystore.com/about"),
])
def test_each_link_is_recognised_and_tidied(typed, platform, tidy):
    link = socials.clean_link(typed)
    assert link == tidy and socials.platform_of(link).key == platform


@pytest.mark.parametrize("typed", [
    "@ana", "not a link", "javascript:alert(1)", "ftp://x.com/a", "https://user:pw@x.com", "ana", "", "https://x",
])
def test_things_that_are_not_links_are_refused(typed):
    with pytest.raises(ValueError):
        socials.clean_link(typed)


def test_a_box_of_links_keeps_the_good_ones_and_reports_the_bad():
    links, problems = socials.parse_links("facebook.com/ana.cruz instagram.com/ana\nbad one\n, tiktok.com/@ana\nfacebook.com/ana.cruz")
    assert links == ["https://www.facebook.com/ana.cruz", "https://www.instagram.com/ana", "https://www.tiktok.com/@ana"]
    assert len(problems) == 1 and "space" in problems[0]
    with pytest.raises(forms.ValidationError):
        socials.clean_links_field("facebook.com/ana\nbad one")
    assert len(socials.parse_links("\n".join(f"https://example.com/{i}" for i in range(20)))[0]) == socials.MAX_LINKS


def test_exactly_one_icon_per_pasted_link_and_never_a_made_up_one():
    labels = [label for label, _ in socials.buttons(["https://www.facebook.com/ana.cruz"])]
    assert labels == ["Facebook"]  # a Facebook link does not add a Messenger icon by itself
    both = socials.buttons(["https://www.facebook.com/ana.cruz", "https://m.me/ana.cruz"])
    assert [label for label, _ in both] == ["Facebook", "Messenger"]  # Messenger only when its link is pasted
    assert socials.buttons([]) == [] and socials.buttons(None) == []


def test_unknown_sites_show_their_address_as_the_label():
    assert socials.buttons(["https://mystore.com/about"]) == [("mystore.com", "https://mystore.com/about")]


def test_the_owner_pastes_links_and_shoppers_get_one_icon_each(client):
    business = make_business("Icon Shop", "i@example.com")
    business.is_published = True
    business.save()
    client.force_login(business.owner)
    box = "facebook.com/iconshop\nm.me/iconshop\ninstagram.com/iconshop\nhttps://x.com/iconshop\ntiktok.com/@iconshop"
    assert client.post(reverse("owner:account_details"), {"social_urls": box}).status_code == 302
    business.refresh_from_db()
    assert len(business.social_urls) == 5
    page = client.get(reverse("owner:account_details")).content.decode()
    assert "instagram.com/iconshop" in page  # the box shows what was saved
    client.logout()
    html = client.get(reverse("storefront:home", args=[business.slug])).content.decode()
    for icon in ("bi-facebook", "bi-messenger", "bi-instagram", "bi-twitter-x", "bi-tiktok"):
        assert icon in html
    for url in ("https://www.instagram.com/iconshop", "https://x.com/iconshop", "https://m.me/iconshop"):
        assert f'href="{url}"' in html


def test_a_shopper_sees_the_same_icons_on_their_order_page(client, store, item):
    store.social_urls = ["https://www.instagram.com/theshop"]
    store.save()
    client.post(sf("cart_add"), {"variant": item.pk, "mode": "pack", "qty": 1})
    resp = client.post(sf("checkout"), {"name": "Ana", "phone": "0917 123 4567", "fulfilment": "pickup"})
    page = client.get(resp["Location"]).content.decode()
    assert page.count('href="https://www.instagram.com/theshop"') >= 1 and "bi-instagram" in page and "bi-messenger" not in page and "bi-facebook" not in page


def test_the_shopper_links_reach_the_owner_order_page(client, owner_client, store, item):
    client.post(sf("cart_add"), {"variant": item.pk, "mode": "pack", "qty": 1})
    client.post(sf("checkout"), {"name": "Ana", "phone": "0917 123 4567", "fulfilment": "pickup",
                                 "social_urls": "https://www.facebook.com/ana.cruz\ninstagram.com/ana.cruz"})
    order = Order.objects.get()
    assert order.social_urls == ["https://www.facebook.com/ana.cruz", "https://www.instagram.com/ana.cruz"]
    page = owner_client.get(reverse("owner:order_detail", args=[order.pk])).content.decode()
    for url in ("https://www.facebook.com/ana.cruz", "https://www.instagram.com/ana.cruz"):
        assert f'href="{url}"' in page
    assert "ic-instagram" in page and "ic-facebook" in page and "ic-call" in page
    assert "ic-messenger" not in page and "ic-tiktok" not in page  # only what the shopper shared


def test_checkout_rejects_a_bad_link_and_the_account_prefills_it(client, store, item):
    make_shopper(store, "mia@example.com", username="mia", social_urls=["https://www.instagram.com/mia"])
    client.post(sf("customer_login"), {"username": "mia", "password": PW})
    client.post(sf("cart_add"), {"variant": item.pk, "mode": "pack", "qty": 1})
    page = client.get(sf("checkout")).content.decode()
    assert "https://www.instagram.com/mia" in page
    bad = client.post(sf("checkout"), {"name": "Mia", "phone": "0917 123 4567", "fulfilment": "pickup", "social_urls": "@mia"})
    assert bad.status_code == 200 and "is only a name" in bad.content.decode() and not Order.objects.exists()
    assert Customer.objects.get().social_urls == ["https://www.instagram.com/mia"]


def test_automatic_messenger_is_gone():
    from django.urls import resolve
    from django.urls.exceptions import Resolver404

    with pytest.raises(Resolver404):
        resolve("/webhooks/meta/")
    import importlib

    for gone in ("orders.meta_webhook",):
        with pytest.raises(ImportError):
            importlib.import_module(gone)
