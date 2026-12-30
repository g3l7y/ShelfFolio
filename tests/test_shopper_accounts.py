"""Shopper accounts: sign-up fields, welcome email, the two pop-ups, username login, Google
set-up, older accounts, checkout prefill, My Account and order again."""

from decimal import Decimal

import pytest
from django.core import mail
from django.urls import reverse
from helpers import PW, make_shopper, sf, signup_data
from test_customers import google, google_round_trip, other_store, profile, sf2  # noqa: F401

from catalog import psgc
from catalog.models import Business, Category, Customer, Product, Variant
from orders.models import Order

pytestmark = pytest.mark.django_db


@pytest.fixture
def store():
    return Business.default()


@pytest.fixture
def item(store):
    cat = Category.objects.create(name="PAPER", slug="paper", business=store)
    p = Product.objects.create(name="BOND PAPER", slug="bond-paper", category=cat, business=store)
    return Variant.objects.create(product=p, pack_unit="1 REAM", pack_price=Decimal("100.00"),
                                  piece_price=Decimal("2.00"))


def signup(client, email="mia@example.com", **extra):
    return client.post(sf("customer_signup"), signup_data(email, **extra))


# ---------------------------------------------------------------- sign-up


@pytest.mark.parametrize("missing", ["first_name", "last_name", "username", "email", "password",
                                     "confirm_password", "street", "city", "province", "phone"])
def test_signup_needs_every_required_field(client, store, missing):
    r = signup(client, **{missing: ""})
    assert r.status_code == 200 and Customer.objects.count() == 0


def test_barangay_is_needed_now_that_it_is_a_list(client, store):
    assert signup(client, barangay="").status_code == 200 and Customer.objects.count() == 0


def test_signup_saves_everything_and_goes_to_homepage(client, store):
    r = signup(client)
    assert r.status_code == 302 and r["Location"] == sf("home")
    c = Customer.objects.get()
    assert (c.username, c.city, c.province, c.street, c.phone) == (
        "mia_x", "City of Dasmariñas", "Cavite", "12 Rizal St", "0917 123 4567")
    assert c.profile_complete and c.business == store


def test_username_rules_and_uniqueness_per_store(client, store):
    assert signup(client, username="a b").status_code == 200  # spaces
    assert signup(client, username="me@x").status_code == 200  # '@' is for emails
    assert signup(client, username="ab").status_code == 200  # too short
    assert signup(client, username="Mia_Shop").status_code == 302
    client.post(sf("customer_logout"))
    dup = signup(client, email="other@example.com", username="MIA_shop")  # same name, any case
    assert dup.status_code == 200 and "taken" in dup.content.decode()
    # the same username is fine at ANOTHER store
    shop2 = other_store()
    r = client.post(sf2("customer_signup", shop2), signup_data("other@example.com", username="mia_shop"))
    assert r.status_code == 302


def test_signup_page_shows_every_label(client, store):
    html = client.get(sf("customer_signup")).content.decode()
    for label in ("First Name", "Last Name", "Username", "Email Address", "Password", "Confirm Password",
                  "House No. And Street", "Barangay", "City Or Municipality", "Province",
                  "Contact Number"):
        assert label.lower() in html.lower(), label


# ---------------------------------------------------------------- welcome email


def test_welcome_email_is_sent_once_to_the_signup_address(client, store):
    signup(client)
    assert len(mail.outbox) == 1
    m = mail.outbox[0]
    assert m.to == ["mia@example.com"] and m.subject == "Welcome to Emel James Store"
    assert "Welcome to Emel James Store" in m.body and "mia_x" in m.body
    assert Customer.objects.get().welcome_sent


def test_signup_still_works_when_email_fails(client, store, settings, monkeypatch):
    def boom(self, *a, **k):
        raise OSError("mail down")

    monkeypatch.setattr("django.core.mail.EmailMultiAlternatives.send", boom)
    assert signup(client).status_code == 302 and Customer.objects.count() == 1


# ---------------------------------------------------------------- social pop-up


def test_social_popup_shows_once_after_signup_and_can_be_ignored(client, store):
    signup(client)
    home = client.get(sf("home")).content.decode()
    assert 'id="sf-social"' in home and "Maybe later" in home and "btn-close" in home
    assert 'id="sf-social"' not in client.get(sf("home")).content.decode()  # only once
    assert Customer.objects.get().social_urls == []  # closing connects nothing


def test_social_popup_not_shown_to_guests_or_on_login(client, store):
    assert 'id="sf-social"' not in client.get(sf("home")).content.decode()
    make_shopper(store, username="mia")
    client.post(sf("customer_login"), {"username": "mia", "password": PW})
    assert 'id="sf-social"' not in client.get(sf("home")).content.decode()


def test_social_save_stores_pasted_links_and_rejects_nonsense(client, store):
    signup(client)
    r = client.post(sf("customer_social"), {"social_urls": "https://www.facebook.com/mia.cruz\ninstagram.com/mia"})
    assert r["Location"] == sf("home")
    assert Customer.objects.get().social_urls == ["https://www.facebook.com/mia.cruz", "https://www.instagram.com/mia"]
    client.post(sf("customer_social"), {"social_urls": "not valid!!"})
    assert len(Customer.objects.get().social_urls) == 2  # nonsense is refused and nothing changes
    assert client.post(sf("customer_social"), {"social_urls": "x"}).status_code == 302


def test_social_endpoint_needs_login(client, store):
    r = client.post(sf("customer_social"), {"social_urls": "facebook.com/mia.cruz"})
    assert r["Location"] == sf("customer_login")


# ---------------------------------------------------------------- login


def test_login_with_username_and_password(client, store):
    signup(client)
    client.post(sf("customer_logout"))
    r = client.post(sf("customer_login"), {"username": "MIA_X", "password": PW})
    assert r.status_code == 302 and client.get(sf("customer_account")).status_code == 200
    client.post(sf("customer_logout"))
    bad = client.post(sf("customer_login"), {"username": "mia_x", "password": "nope"})
    assert bad.status_code == 200 and "username, email or password" in bad.content.decode()
    assert "Username" in client.get(sf("customer_login")).content.decode()


def test_username_login_does_not_cross_stores(client, store):
    shop2 = other_store()
    signup(client)
    client.post(sf("customer_logout"))
    r = client.post(sf2("customer_login", shop2), {"username": "mia_x", "password": PW})
    assert r.status_code == 200


# ---------------------------------------------------------------- older accounts


def legacy(store):
    c = Customer(business=store, email="old@example.com", full_name="Olga", welcome_sent=True)
    c.set_password(PW)
    c.save()
    return c


def test_older_account_can_log_in_by_email_then_must_finish_profile(client, store):
    c = legacy(store)
    assert not c.profile_complete
    assert set(c.missing_profile) == {"username", "phone", "street", "city", "province"}
    r = client.post(sf("customer_login"), {"username": "old@example.com", "password": PW})
    assert r["Location"].startswith(sf("customer_complete"))
    # blocked everywhere else until done
    for name in ("home", "shop", "cart", "customer_account", "checkout"):
        assert client.get(sf(name))["Location"] == sf("customer_complete"), name
    page = client.get(sf("customer_complete")).content.decode()
    assert "Set up" in page or "complete your account" in page.lower()
    assert 'name="password"' not in page  # already has a password
    assert 'data-bs-dismiss' not in page and "btn-close" not in page  # cannot be closed
    # incomplete data keeps them there
    assert client.post(sf("customer_complete"), signup_data("old@example.com", city="")).status_code == 200
    r = client.post(sf("customer_complete"), signup_data("old@example.com", username="olga", first_name="Olga", last_name="R"))
    assert r["Location"] == sf("home")
    c.refresh_from_db()
    assert c.profile_complete and c.full_name == "Olga R" and c.check_password(PW)
    assert client.get(sf("shop")).status_code == 200
    assert len(mail.outbox) == 0  # existing shoppers get no surprise welcome email
    # from now on: username login
    client.post(sf("customer_logout"))
    assert client.post(sf("customer_login"), {"username": "olga", "password": PW}).status_code == 302
    assert client.get(sf("shop")).status_code == 200


def test_logout_is_allowed_while_incomplete(client, store):
    legacy(store)
    client.post(sf("customer_login"), {"username": "old@example.com", "password": PW})
    client.post(sf("customer_logout"))
    assert client.get(sf("shop")).status_code == 200


# ---------------------------------------------------------------- Google


def test_google_new_account_must_finish_setup_then_gets_email_and_social_popup(client, store, google):
    r = google_round_trip(client, sf("google_start"), profile("Zed@Example.com"))
    assert r["Location"] == sf("customer_complete")
    assert len(mail.outbox) == 0  # nothing yet, set-up is not done
    assert client.get(sf("shop"))["Location"] == sf("customer_complete")  # blocked
    page = client.get(sf("customer_complete")).content.decode()
    for name in ("first_name", "last_name", "username", "password", "confirm_password", "street", "city",
                 "province", "phone"):
        assert f'name="{name}"' in page
    assert 'value="Zed"' in page and 'value="Reyes"' in page  # name from Google is split and suggested
    # password is required
    bad = client.post(sf("customer_complete"), signup_data("zed@example.com", username="zed", password="", confirm_password=""))
    assert bad.status_code == 200 and client.get(sf("shop")).status_code == 302
    bad = client.post(sf("customer_complete"), signup_data("zed@example.com", username="zed", confirm_password="Different-77x"))
    assert bad.status_code == 200
    ok = client.post(sf("customer_complete"), signup_data("zed@example.com", username="zed", first_name="Zed", last_name="R"))
    assert ok["Location"] == sf("home")
    c = Customer.objects.get()
    assert c.has_password and c.check_password(PW) and c.profile_complete and c.full_name == "Zed R"
    assert [m.to for m in mail.outbox] == [["zed@example.com"]]
    assert mail.outbox[0].subject == "Welcome to Emel James Store"
    assert 'id="sf-social"' in client.get(sf("home")).content.decode()
    # a username/password login now works too
    client.post(sf("customer_logout"))
    assert client.post(sf("customer_login"), {"username": "zed", "password": PW}).status_code == 302


def test_google_account_used_before_logs_straight_in(client, store, google):
    google_round_trip(client, sf("google_start"), profile("zed@example.com"))
    client.post(sf("customer_complete"), signup_data("zed@example.com", username="zed"))
    client.post(sf("customer_logout"))
    mail.outbox.clear()
    r = google_round_trip(client, sf("google_start"), profile("zed@example.com"))
    assert r["Location"] == sf("home")
    assert Customer.objects.count() == 1 and len(mail.outbox) == 0
    assert 'id="sf-social"' not in client.get(sf("home")).content.decode()


def test_google_setup_username_must_be_free(client, store, google):
    make_shopper(store, "other@example.com", username="zed")
    google_round_trip(client, sf("google_start"), profile("zed@example.com"))
    r = client.post(sf("customer_complete"), signup_data("zed@example.com", username="zed"))
    assert r.status_code == 200 and "taken" in r.content.decode()


# ---------------------------------------------------------------- checkout, account, perks


def cart_and_checkout_page(client, item):
    client.post(sf("cart_add"), {"variant": item.pk, "mode": "pack", "qty": 1})
    return client.get(sf("checkout"))


def test_checkout_is_prefilled_from_the_account(client, store, item):
    make_shopper(store, "mia@example.com", username="mia", social_urls=["https://www.facebook.com/mia.cruz"])
    client.post(sf("customer_login"), {"username": "mia", "password": PW})
    form = cart_and_checkout_page(client, item).context["form"]
    assert form.initial["name"] == "Mia Cruz" and form.initial["phone"] == "0917 123 4567"
    assert form.initial["email"] == "mia@example.com" and form.initial["social_urls"] == ["https://www.facebook.com/mia.cruz"]
    assert (form.initial["street"], form.initial["city"], form.initial["province"]) == (
        "12 Rizal St", "City of Dasmariñas", "Cavite")


def test_guest_checkout_has_same_fields_and_works_without_account(client, store, item):
    form = cart_and_checkout_page(client, item).context["form"]
    for name in ("name", "phone", "email", "social_urls", "street", "barangay", "city", "province"):
        assert name in form.fields
    assert not form.fields["email"].required
    client.post(sf("checkout"), {"name": "Guest", "phone": "0917 123 4567", "fulfilment": "pickup"})
    order = Order.objects.get()
    assert order.customer is None and order.name == "Guest"


def test_delivery_needs_province(client, store, item):
    client.post(sf("cart_add"), {"variant": item.pk, "mode": "pack", "qty": 1})
    r = client.post(sf("checkout"), {"name": "G", "phone": "0917 123 4567", "fulfilment": "delivery",
                                      "street": "1 A St", "city": "Imus"})
    assert r.status_code == 200 and "province" in r.content.decode().lower()


def test_my_account_edits_details_and_keeps_usernames_unique(client, store):
    make_shopper(store, "mia@example.com", username="mia")
    make_shopper(store, "bob@example.com", username="bob", full_name="Bob")
    client.post(sf("customer_login"), {"username": "mia", "password": PW})
    imus = psgc.barangays("Cavite", "Imus")[0]
    data = signup_data("mia@example.com", username="mia", city="Imus", province="Cavite", barangay=imus)
    assert client.post(sf("customer_account"), data).status_code == 302
    assert Customer.objects.get(username="mia").city == "City of Imus"
    # username and contact number are read-only here (they change under Account Credentials)
    ignored = client.post(sf("customer_account"), {**data, "username": "BOB", "phone": "0999 000 1111"})
    assert ignored.status_code == 302
    mia = Customer.objects.get(email="mia@example.com")
    assert mia.username == "mia" and mia.phone == "0917 123 4567"
    bad = client.post(sf("customer_account"), {**data, "province": ""})
    assert bad.status_code == 200
    assert "mia@example.com" in client.get(sf("customer_account")).content.decode()


def test_order_history_and_order_again(client, store, item):
    make_shopper(store, "mia@example.com", username="mia")
    client.post(sf("customer_login"), {"username": "mia", "password": PW})
    client.post(sf("cart_add"), {"variant": item.pk, "mode": "pack", "qty": 3})
    client.post(sf("checkout"), {"name": "Mia", "phone": "0917 123 4567", "fulfilment": "pickup"})
    order = Order.objects.get()
    assert order.reference in client.get(sf("my_orders")).content.decode()
    assert sf("order_detail", order.token) in client.get(sf("my_orders")).content.decode()
    assert sf("order_reorder", order.token) in client.get(sf("order_detail", order.token)).content.decode()
    assert not client.get(sf("cart")).context["lines"]
    r = client.post(sf("order_reorder", order.token))
    assert r["Location"] == sf("cart")
    lines = client.get(sf("cart")).context["lines"]
    assert [(x["variant"], x["mode"], x["qty"]) for x in lines] == [(item, "pack", 3)]


def test_order_again_is_only_for_the_owner_of_the_order(client, store, item):
    make_shopper(store, "mia@example.com", username="mia")
    other = make_shopper(store, "bob@example.com", username="bob", full_name="Bob")
    client.post(sf("customer_login"), {"username": "mia", "password": PW})
    client.post(sf("cart_add"), {"variant": item.pk, "mode": "pack", "qty": 1})
    client.post(sf("checkout"), {"name": "Mia", "phone": "0917 123 4567", "fulfilment": "pickup"})
    order = Order.objects.get()
    client.post(sf("customer_logout"))
    r = client.post(sf("order_reorder", order.token))  # a guest with the link
    assert r["Location"] == sf("customer_login") and not client.get(sf("cart")).context["lines"]
    client.post(sf("customer_login"), {"username": "bob", "password": PW})
    client.post(sf("order_reorder", order.token))  # another shopper
    assert not client.get(sf("cart")).context["lines"] and other.orders.count() == 0


def test_order_again_skips_items_no_longer_sold(client, store, item):
    make_shopper(store, "mia@example.com", username="mia")
    client.post(sf("customer_login"), {"username": "mia", "password": PW})
    client.post(sf("cart_add"), {"variant": item.pk, "mode": "pack", "qty": 1})
    client.post(sf("checkout"), {"name": "Mia", "phone": "0917 123 4567", "fulfilment": "pickup"})
    order = Order.objects.get()
    item.is_active = False
    item.save()
    r = client.post(sf("order_reorder", order.token), follow=True)
    assert "none of those items" in r.content.decode().lower()
    assert not client.get(sf("cart")).context["lines"]


def test_shopper_account_is_still_not_an_owner_account(client, store):
    from django.contrib.auth import get_user_model

    signup(client)
    assert get_user_model().objects.count() == 0
    assert client.get(reverse("owner:dashboard")).status_code == 302
