"""My Orders page: header icon, 'Track current orders' and 'Order history' tabs, guests and account holders,
and that everything a shopper gives at checkout is recorded for the owner."""

from decimal import Decimal

import pytest
from django.core.cache import cache
from helpers import PW, make_shopper, sf

from catalog.models import Business, Category, Customer, Product, Variant
from orders.models import Order, StatusChange

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()


@pytest.fixture
def item():
    cat = Category.objects.create(name="PAPER", slug="paper")
    p = Product.objects.create(name="BOND PAPER", slug="bond-paper", category=cat)
    return Variant.objects.create(product=p, pack_unit="1 REAM", pack_price=Decimal("100.00"), piece_price=Decimal("2.00"))


def panel(response):
    """Only the orders area of the page (the header's notifications and toasts also mention order numbers)."""
    return response.content.decode().split('class="sf-panel sf-opanel"', 1)[-1]


def order_as(client, item, **over):
    client.post(sf("cart_add"), {"variant": item.pk, "mode": "pack", "qty": 2})
    data = {"name": "Ana Cruz", "phone": "0917 123 4567", "fulfilment": "pickup"}
    data.update(over)
    assert client.post(sf("checkout"), data).status_code == 302
    return Order.objects.order_by("-pk").first()


def login(client):
    shopper = make_shopper(Business.default(), "mia@example.com", username="mia")
    client.post(sf("customer_login"), {"username": "mia", "password": PW})
    return shopper


def test_header_has_orders_icon_between_cart_and_wishlist(client):
    html = client.get(sf("home")).content.decode()
    cart, orders, wish = (html.index(x) for x in ('aria-label="Cart', 'aria-label="My orders"', 'aria-label="Wishlist'))
    assert cart < orders < wish
    assert f'href="{sf("my_orders")}" class="sf-icon-link" aria-label="My orders"' in html


def test_guest_sees_locked_history_and_must_search(client, item):
    html = client.get(sf("my_orders")).content.decode()
    assert "Track current orders" in html and "is-locked" in html and "Log in</a> to see your order history" in html
    assert "?tab=history" not in html
    # even if they type the history address, they get the tracking tab
    assert "is-locked" in client.get(sf("my_orders") + "?tab=history").content.decode()


def test_guest_tracks_by_number_or_phone_and_sees_status(client, item):
    order = order_as(client, item)
    order.set_status(Order.Status.PREPARING)
    fresh = client.__class__()
    for data in ({"reference": order.reference}, {"phone": "+63 917 123 4567"}):
        html = fresh.post(sf("my_orders"), data).content.decode()
        assert order.reference in html and "Preparing" in html and order.token in html
    assert "could not find" in fresh.post(sf("my_orders"), {"reference": "ZZZZ-ZZZZ"}).content.decode()


def test_guest_search_hides_finished_orders_unless_number_given(client, item):
    done = order_as(client, item)
    done.set_status(Order.Status.CANCELLED, by="shopper")
    fresh = client.__class__()
    by_phone = fresh.post(sf("my_orders"), {"phone": "09171234567"}).content.decode()
    assert done.reference not in by_phone and "finished order" in by_phone
    assert done.reference in fresh.post(sf("my_orders"), {"reference": done.reference}).content.decode()


def test_guest_track_is_rate_limited(client, item):
    for _ in range(10):
        client.post(sf("my_orders"), {"phone": "09990000000"})
    assert "too often" in client.post(sf("my_orders"), {"phone": "09990000000"}).content.decode()


def test_account_holder_sees_orders_without_typing_and_history_tab(client, item):
    shopper = login(client)
    current = order_as(client, item)
    assert current.customer == shopper  # linked to the account at checkout
    past = order_as(client, item)
    past.set_status(Order.Status.CANCELLED, by="shopper")
    page = panel(client.get(sf("my_orders")))
    assert current.token in page and past.token not in page and "In Progress" in page
    assert "is-locked" not in page
    hist = panel(client.get(sf("my_orders") + "?tab=history"))
    assert past.token in hist and current.token not in hist and "Cancelled" in hist


def test_account_orders_follow_the_account_across_devices(client, item):
    login(client)
    order = order_as(client, item)
    other = client.__class__()
    other.post(sf("customer_login"), {"username": "mia", "password": PW})
    assert order.token in panel(other.get(sf("my_orders")))


def test_other_shoppers_orders_stay_private(client, item):
    login(client)
    mine = order_as(client, item)
    guest = client.__class__()
    guest_order = order_as(guest, item, name="Bea", phone="0922 000 1111")
    page = panel(client.get(sf("my_orders")))
    assert mine.token in page and guest_order.token not in page


def test_progress_steps_follow_status_and_pickup_vs_delivery(client, item):
    order = order_as(client, item)
    assert [s for _l, s in order.progress] == ["current", "todo", "todo", "todo", "todo"]
    order.set_status(Order.Status.DELIVERED)
    assert [s for _l, s in order.progress] == ["done"] * 5
    assert order.progress[-1][0] == "Picked up" and order.progress[-2][0] == "Ready for Pickup"
    order.set_status(Order.Status.CANCELLED)
    assert order.progress == []


def test_every_detail_the_shopper_gives_is_recorded_for_the_owner(client, item):
    order = order_as(
        client, item, name="Ana Cruz", phone="0917 123 4567", email="ana@example.com",
        messenger="https://www.facebook.com/ana.cruz", notify_via=["email"], notes="Please wrap it",
        fulfilment="delivery", street="1 Main St", province="Cavite", city="Dasmarinas City", barangay="Burol",
    )
    order.refresh_from_db()
    assert (order.name, order.phone, order.email) == ("Ana Cruz", "0917 123 4567", "ana@example.com")
    assert "ana.cruz" in order.messenger and order.notify_via == "email"
    assert order.street == "1 Main St" and order.city and order.province == "Cavite"
    assert order.items.get().qty == 2 and order.notes.get().body == "Please wrap it"
    assert StatusChange.objects.filter(order=order, new_status="in_progress").exists()
    order.set_status(Order.Status.PREPARING)
    assert order.history.count() == 2
    # the owner sees it all
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Group

    from dashboard.permissions import OWNER_GROUP

    group, _ = Group.objects.get_or_create(name=OWNER_GROUP)
    user = get_user_model().objects.create_user("boss", password="pw-12345-xyz")
    user.groups.add(group)
    owner = client.__class__()
    owner.force_login(user)
    detail = owner.get(f"/owner/orders/{order.pk}/")
    html = detail.content.decode() if detail.status_code == 200 else ""
    assert order.reference in html and "ana@example.com" in html and "0917 123 4567" in html
    assert "ana.cruz" in html and "1 Main St" in html and "Guest" in html


def test_no_password_is_kept_in_clear_text():
    shopper = make_shopper(Business.default(), "mia@example.com", username="mia")
    assert shopper.password != PW and shopper.password.startswith(("pbkdf2_", "argon2", "scrypt", "bcrypt"))
    assert not any(f.name == "password" for f in Order._meta.get_fields())


def test_tracking_form_page_lets_the_browser_send_its_origin(client):
    # "no-referrer" makes Chrome post "Origin: null", which CSRF protection rejects.
    assert client.get(sf("my_orders"))["Referrer-Policy"] == "same-origin"
    assert client.get(sf("my_orders"))["X-Robots-Tag"].startswith("noindex")


def test_order_page_forms_can_be_submitted_from_a_browser(client, item):
    # The cancel, confirm, add-note and reorder forms live here: "no-referrer" would get them all rejected.
    order = order_as(client, item)
    page = client.get(sf("order_detail", order.token))
    assert page["Referrer-Policy"] == "same-origin"
    assert "data-confirm=" in page.content.decode() and "js/popup.js" in page.content.decode()


@pytest.mark.parametrize("has_account", [False, True])
def test_guest_and_account_holder_can_cancel(client, item, has_account):
    if has_account:
        login(client)
    order = order_as(client, item)
    done = client.post(sf("order_cancel", order.token), {"reason": "changed my mind", "confirmed": "yes"}, follow=True)
    order.refresh_from_db()
    assert order.status == Order.Status.CANCELLED
    assert done.redirect_chain[-1][0] == sf("order_detail", order.token)
    assert "Your order was cancelled." in done.content.decode() and "Cancel this order" not in done.content.decode()


def test_checkout_offers_no_pickup_choice_when_the_store_has_it_off(client, item):
    from orders.models import OrderSettings

    s = OrderSettings.for_business(Business.default())
    s.allow_pickup = False
    s.save()
    client.post(sf("cart_add"), {"variant": item.pk, "mode": "pack", "qty": 1})
    page = client.get(sf("checkout")).content.decode()
    assert "How would you like to get it?" not in page and 'value="pickup"' not in page
    assert 'name="fulfilment" value="delivery" checked' in page


def test_checkout_uses_saved_preferences_instead_of_asking(client, item):
    shopper = login(client)
    shopper.pref_order_email = False
    shopper.save()
    client.post(sf("cart_add"), {"variant": item.pk, "mode": "pack", "qty": 1})
    assert 'name="notify_via"' not in client.get(sf("checkout")).content.decode()
    order = order_as(client, item, email="mia@example.com", notify_via=["email"])
    assert order.notify_via == ""  # their Preferences say no email, whatever the form sends


def test_order_list_card_is_one_tap_target_with_only_the_basics(client, item):
    order = order_as(client, item)
    html = client.post(sf("my_orders"), {"reference": order.reference}).content.decode()
    card = html.split('class="so-card so-tapcard"', 1)[1].split("</article>", 1)[0]
    assert card.count("<a ") == 1 and sf("order_detail", order.token) in card
    assert "1 item" in card and "Order total" in card and "In Progress" in card
    assert "sf-oprog" not in card and "Order Again" not in card and "Checklist" not in card


def test_order_page_has_copy_button_for_the_messenger_message(client, item, settings, monkeypatch):
    order = order_as(client, item, notify_via=[])
    from orders import channels, views

    monkeypatch.setattr(views, "_alert_links", lambda o: [("messenger", "https://m.me/x?ref=y")])
    page = client.get(sf("order_detail", order.token)).content.decode()
    assert 'data-copy="#track-msg"' in page and 'id="track-msg"' in page and "sf-oprog" in page
