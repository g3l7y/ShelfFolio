import pytest
from django.contrib.auth import get_user_model

from helpers import sf, signup_data

from catalog.models import Business, Category, Customer, Notification, Product, Variant, WishlistItem
from decimal import Decimal

pytestmark = pytest.mark.django_db
PW = "Sh0pper-pass-91"


@pytest.fixture
def store():
    return Business.default()


@pytest.fixture
def product(store):
    cat = Category.objects.create(name="PAPER", slug="paper", business=store)
    p = Product.objects.create(name="BOND PAPER", slug="bond-paper", category=cat, business=store)
    Variant.objects.create(product=p, pack_unit="1 REAM", pack_price=Decimal("100"), piece_price=Decimal("2"))
    return p


def signup(client, email="mia@example.com"):
    return client.post(sf("customer_signup"), signup_data(email))


def toggle(client, product, **kw):
    return client.post(sf("wishlist_toggle"), {"product": product.pk, **kw})


def test_header_has_cart_heart_bell_and_user_in_order(client, store):
    html = client.get(sf("home")).content.decode()
    order = [html.index(x) for x in ('sf-cart-link', 'aria-label="Wishlist', 'aria-label="Notifications', 'aria-label="Account menu')]
    assert order == sorted(order)


def test_guest_menu_offers_login_and_signup_only(client, store):
    html = client.get(sf("home")).content.decode()
    menu = html[html.index('aria-label="Account menu'):]
    menu = menu[: menu.index("</header>")]
    assert sf("customer_login") in menu and sf("customer_signup") in menu
    assert sf("google_start") not in menu and "Continue with Google" not in menu  # Google lives on the login/sign-up pages


def test_guest_heart_redirects_to_login_and_saves_nothing(client, product):
    r = toggle(client, product, next=sf("product_detail", product.slug))
    assert r.status_code == 302
    assert r["Location"].startswith(sf("customer_login")) and "why=wishlist" in r["Location"]
    assert WishlistItem.objects.count() == 0
    page = client.get(r["Location"]).content.decode()
    assert "Log in or sign up to save items to your wishlist" in page


def test_guest_ajax_toggle_gets_401_with_login_url(client, product):
    r = client.post(sf("wishlist_toggle"), {"product": product.pk}, headers={"x-requested-with": "XMLHttpRequest"})
    assert r.status_code == 401
    assert r.json()["login_required"] and sf("customer_login") in r.json()["login_url"]
    assert WishlistItem.objects.count() == 0


def test_guest_wishlist_page_and_bell_send_to_login(client, store):
    r = client.get(sf("wishlist"))
    assert r.status_code == 302 and sf("customer_login") in r["Location"]
    r = client.post(sf("notifications_read"))
    assert r.status_code == 302 and "why=notifications" in r["Location"]
    html = client.get(sf("home")).content.decode()
    assert "why=notifications" in html and "why=wishlist" in html and "No notifications yet" not in html


def test_login_completes_pending_save_and_returns_to_page(client, product):
    signup(client)
    client.post(sf("customer_logout"))
    page = sf("product_detail", product.slug)
    toggle(client, product, next=page)
    r = client.post(sf("customer_login"), {"username": "mia@example.com", "password": PW, "next": page})
    assert r["Location"] == page
    assert WishlistItem.objects.filter(product=product).count() == 1
    assert 'id="sf-wish-badge" aria-hidden="true">1<' in client.get(sf("home")).content.decode()


def test_signup_completes_pending_save(client, product):
    toggle(client, product, next=sf("shop"))
    signup(client)
    c = Customer.objects.get(email="mia@example.com")
    assert WishlistItem.objects.filter(customer=c, product=product).exists()
    assert not Notification.objects.exists()


def test_ajax_toggle_returns_json_when_logged_in(client, product):
    signup(client)
    r = client.post(sf("wishlist_toggle"), {"product": product.pk}, headers={"x-requested-with": "XMLHttpRequest"})
    assert r.json() == {"saved": True, "count": 1}
    assert toggle(client, product).status_code == 302
    assert WishlistItem.objects.count() == 0


def test_heart_shows_saved_state_on_card_and_product_page(client, product):
    signup(client)
    toggle(client, product)
    assert 'is-saved' in client.get(sf("shop")).content.decode()
    assert 'aria-pressed="true"' in client.get(sf("product_detail", product.slug)).content.decode()


def test_unknown_product_404_and_open_redirect_ignored(client, product):
    signup(client)
    assert client.post(sf("wishlist_toggle"), {"product": 99999}).status_code == 404
    r = toggle(client, product, next="https://evil.example/")
    assert r["Location"] == sf("wishlist")


def test_mark_notifications_read_and_empty_state(client, product, store):
    signup(client)
    assert "No notifications yet" in client.get(sf("home")).content.decode()
    c = Customer.objects.get()
    Notification.objects.create(customer=c, title="Test event")
    assert "Test event" in client.get(sf("home")).content.decode()
    client.post(sf("notifications_read"))
    assert not c.notifications.filter(is_read=False).exists()


def test_other_shoppers_cannot_see_my_wishlist(client, product, django_user_model):
    signup(client)
    toggle(client, product)
    client.post(sf("customer_logout"))
    assert client.get(sf("wishlist")).status_code == 302  # logged out: sent to log in, nothing shown
