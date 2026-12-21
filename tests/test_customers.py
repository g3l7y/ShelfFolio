import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.urls import reverse

from helpers import make_shopper, sf, signup_data

from catalog.models import Business, Customer

pytestmark = pytest.mark.django_db

PW = "Sh0pper-pass-91"


@pytest.fixture
def store():
    return Business.default()


def signup(client, email="mia@example.com", **extra):
    return client.post(sf("customer_signup"), signup_data(email, **extra))


def test_header_shows_login_and_signup_links(client, store):
    html = client.get(sf("home")).content.decode()
    assert sf("customer_login") in html and sf("customer_signup") in html


def test_signup_creates_customer_and_logs_in(client, store):
    r = signup(client)
    assert r.status_code == 302
    c = Customer.objects.get(email="mia@example.com")
    assert c.business == store and c.full_name == "Mia Cruz"
    assert "Mia Cruz" in client.get(sf("home")).content.decode()


def test_signup_rejects_duplicate_email_and_weak_password(client, store):
    signup(client)
    client.post(sf("customer_logout"))
    assert "already exists" in signup(client).content.decode()
    r = signup(client, email="b@example.com", password="123", confirm_password="123")
    assert r.status_code == 200 and not Customer.objects.filter(email="b@example.com").exists()


def test_login_and_logout(client, store):
    signup(client)
    client.post(sf("customer_logout"))
    assert client.get(sf("customer_account")).status_code == 302
    r = client.post(sf("customer_login"), {"username": "MIA@example.com", "password": PW})
    assert r.status_code == 302
    assert client.get(sf("customer_account")).status_code == 200
    client.post(sf("customer_logout"))
    assert client.get(sf("customer_account")).status_code == 302


def test_wrong_password_fails(client, store):
    signup(client)
    client.post(sf("customer_logout"))
    r = client.post(sf("customer_login"), {"username": "mia@example.com", "password": "nope"})
    assert r.status_code == 200 and not client.session.get("shoppers")


def make_owner(email="own@example.com"):
    owner = get_user_model().objects.create_user(email, email, PW)
    owner.groups.add(Group.objects.get_or_create(name="Owner")[0])
    return owner


def test_owner_cannot_use_shopper_login_unless_a_shopper_account_exists(client, store):
    make_owner()
    r = client.post(sf("customer_login"), {"username": "own@example.com", "password": PW})
    assert r.status_code == 200 and not client.session.get("shoppers")
    # Signing up at the store makes a SEPARATE shopper account; it works only after that.
    signup(client, email="own@example.com")
    client.post(sf("customer_logout"))
    r = client.post(sf("customer_login"), {"username": "own@example.com", "password": PW})
    assert r.status_code == 302
    assert get_user_model().objects.filter(email="own@example.com").count() == 1  # still one owner


def test_shopper_cannot_enter_owner_area_or_owner_login(client, store):
    signup(client)
    assert client.get(reverse("owner:dashboard")).status_code == 302  # sent to the owner login
    assert "_auth_user_id" not in client.session
    client.post(sf("customer_logout"))
    r = client.post(reverse("owner:login"), {"username": "mia@example.com", "password": PW})
    assert r.status_code == 200 and "_auth_user_id" not in client.session
    assert not get_user_model().objects.filter(email="mia@example.com").exists()


def test_signup_creates_no_django_user(client, store):
    signup(client)
    assert get_user_model().objects.count() == 0


def other_store():
    owner = get_user_model().objects.create_user("o2@example.com", "o2@example.com", PW)
    return Business.objects.create(owner=owner, name="Other Shop", slug="other-shop", is_published=True)


def sf2(name, shop):
    return reverse(f"storefront:{name}", args=[shop.slug])


def test_shopper_account_works_only_at_its_own_store(client, store):
    shop2 = other_store()
    signup(client)
    client.post(sf("customer_logout"))
    r = client.post(sf2("customer_login", shop2), {"username": "mia@example.com", "password": PW})
    assert r.status_code == 200 and not client.session.get("shoppers")
    assert client.get(sf2("customer_account", shop2)).status_code == 302
    # still fine at its own store
    r = client.post(sf("customer_login"), {"username": "mia@example.com", "password": PW})
    assert r.status_code == 302
    assert client.get(sf("customer_account")).status_code == 200
    # logged in at store 1 does NOT mean logged in at store 2 (same browser)
    assert client.get(sf2("customer_account", shop2)).status_code == 302
    assert "Hi, Mia" not in client.get(sf2("home", shop2)).content.decode()


def test_same_email_can_have_separate_accounts_in_two_stores(client, store):
    shop2 = other_store()
    signup(client)
    r = client.post(sf2("customer_signup", shop2), signup_data(
        "mia@example.com", first_name="Mia", last_name="Other", password="Different-pass-77",
        confirm_password="Different-pass-77"))
    assert r.status_code == 302
    assert Customer.objects.filter(email="mia@example.com").count() == 2
    mine, theirs = Customer.objects.get(business=store), Customer.objects.get(business=shop2)
    assert mine.password != theirs.password and theirs.full_name == "Mia Other"
    # each store sees only its own shopper
    assert client.get(sf("customer_account")).context["customer"] == mine
    assert client.get(sf2("customer_account", shop2)).context["customer"] == theirs
    # logging out of one store leaves the other
    client.post(sf("customer_logout"))
    assert client.get(sf("customer_account")).status_code == 302
    assert client.get(sf2("customer_account", shop2)).status_code == 200


def test_duplicate_email_is_per_store(client, store):
    shop2 = other_store()
    signup(client)
    client.post(sf("customer_logout"))
    assert "already exists" in signup(client).content.decode()
    assert Customer.objects.filter(email="mia@example.com").count() == 1


def test_session_cannot_be_forged_to_another_store(client, store):
    shop2 = other_store()
    signup(client)
    mine = Customer.objects.get()
    s = client.session
    s["shoppers"] = {str(shop2.pk): mine.pk}  # a customer id planted under another store
    s.save()
    assert client.get(sf2("customer_account", shop2)).status_code == 302


def test_deactivated_shopper_cannot_log_in_or_stay_in(client, store):
    signup(client)
    Customer.objects.update(is_active=False)
    assert client.get(sf("customer_account")).status_code == 302
    client.post(sf("customer_logout"))
    r = client.post(sf("customer_login"), {"username": "mia@example.com", "password": PW})
    assert r.status_code == 200


def test_owner_login_and_shopper_login_are_independent_sessions(client, store):
    make_owner()
    client.post(reverse("owner:login"), {"username": "own@example.com", "password": PW})
    assert client.get(reverse("owner:dashboard")).status_code == 200
    signup(client)
    assert client.get(sf("customer_account")).status_code == 200
    client.post(sf("customer_logout"))
    assert client.get(reverse("owner:dashboard")).status_code == 200  # owner stays logged in


def test_account_menu_has_no_google_entry_but_login_pages_do(client, store):
    html = client.get(sf("home")).content.decode()
    menu = html[html.index('aria-label="Account menu'):]
    assert "Continue with Google" not in menu[: menu.index("</header>")]
    for name in ("customer_login", "customer_signup"):
        assert sf("google_start") in client.get(sf(name)).content.decode()


def test_next_redirect_is_safe(client, store):
    signup(client)
    client.post(sf("customer_logout"))
    r = client.post(sf("customer_login"), {"username": "mia@example.com", "password": PW, "next": "https://evil.example/"})
    assert r["Location"] == sf("home")


def test_logout_requires_post(client, store):
    assert client.get(sf("customer_logout")).status_code == 405


def test_prefixed_storefront_has_account_pages(client, store):
    r = client.get(reverse("storefront:customer_signup", args=[store.slug]))
    assert r.status_code in (200, 404)


# ---------------------------------------------------------------- Google sign-in (allauth)
from unittest import mock
from urllib.parse import parse_qs, urlparse

from allauth.socialaccount.models import SocialAccount, SocialLogin
from allauth.socialaccount.providers.google.provider import GoogleProvider
from allauth.socialaccount.providers.oauth2.client import OAuth2Client
from allauth.socialaccount.providers.google.views import GoogleOAuth2Adapter


@pytest.fixture
def google(settings):
    settings.GOOGLE_CLIENT_ID = "cid"
    settings.GOOGLE_CLIENT_SECRET = "secret"
    settings.SOCIALACCOUNT_PROVIDERS = {
        "google": {"APPS": [{"client_id": "cid", "secret": "secret", "key": ""}], "SCOPE": ["profile", "email"]}
    }


def google_round_trip(client, start_url, profile, params=None):
    """Click a start link, pretend to be Google, and return the final response."""
    r = client.get(start_url, params or {})
    while r.status_code == 302 and "accounts.google.com" not in r["Location"]:
        r = client.get(r["Location"])
    assert r["Location"].startswith("https://accounts.google.com/")
    state = parse_qs(urlparse(r["Location"]).query)["state"][0]

    def fake_login(self, request, app, token, **kw):
        from allauth.socialaccount.providers import registry

        provider = registry.get_class("google")(request, app=app)
        return provider.sociallogin_from_response(request, profile)

    with mock.patch.object(OAuth2Client, "get_access_token", return_value={"access_token": "t"}), \
         mock.patch.object(GoogleOAuth2Adapter, "complete_login", fake_login):
        return client.get(reverse("google_callback"), {"code": "abc", "state": state}, follow=False)


def finish_setup(client, username, **extra):
    """Fill in the Google set-up pop-up."""
    data = signup_data("zed@example.com", username=username, **extra)
    return client.post(sf("customer_complete"), data)


def profile(email, name="Zed Reyes", verified=True):
    return {"sub": email, "email": email, "email_verified": verified, "name": name,
            "given_name": name.split()[0], "family_name": name.split()[-1]}


def test_google_buttons_present(client, store):
    for name in ("customer_login", "customer_signup"):
        assert sf("google_start") in client.get(sf(name)).content.decode()
    assert reverse("accounts:google") in client.get(reverse("owner:login")).content.decode()
    assert reverse("accounts:google") in client.get(reverse("accounts:signup")).content.decode()


def test_google_not_configured_returns_to_login(client, store, settings):
    settings.GOOGLE_CLIENT_ID = settings.GOOGLE_CLIENT_SECRET = ""
    assert client.get(sf("google_start"))["Location"] == sf("customer_login")
    assert client.get(reverse("accounts:google"))["Location"] == reverse("owner:login")


def test_google_creates_store_scoped_shopper_only(client, store, google):
    r = google_round_trip(client, sf("google_start"), profile("Zed@Example.com"))
    assert r["Location"] == sf("customer_complete")  # a new Google account must finish set-up
    c = Customer.objects.get(email="zed@example.com")
    assert c.business == store and c.full_name == "Zed Reyes" and c.password.startswith("!")
    # no Django user and no Google social account exist for a shopper
    assert get_user_model().objects.count() == 0 and SocialAccount.objects.count() == 0
    finish_setup(client, "zed")
    assert client.get(sf("customer_account")).status_code == 200
    assert client.get(reverse("owner:dashboard")).status_code == 302  # not an owner


def test_google_shopper_is_per_store(client, store, google):
    shop2 = other_store()
    google_round_trip(client, sf("google_start"), profile("zed@example.com"))
    assert client.get(sf2("customer_account", shop2)).status_code == 302  # not logged in there
    r = google_round_trip(client, sf2("google_start", shop2), profile("zed@example.com"))
    assert r["Location"] == sf2("customer_complete", shop2)
    assert Customer.objects.filter(email="zed@example.com").count() == 2
    client.post(sf2("customer_complete", shop2), signup_data("zed@example.com", username="zed2"))
    assert client.get(sf2("customer_account", shop2)).status_code == 200


def test_google_logs_in_existing_shopper_without_duplicate(client, store, google):
    signup(client)
    client.post(sf("customer_logout"))
    google_round_trip(client, sf("google_start"), profile("mia@example.com", "Mia"))
    assert Customer.objects.filter(email="mia@example.com").count() == 1
    assert client.get(sf("customer_account")).status_code == 200


def test_google_shopper_with_owner_email_is_a_separate_shopper_not_the_owner(client, store, google):
    owner = make_owner()
    r = google_round_trip(client, sf("google_start"), profile("own@example.com", "O"))
    assert r["Location"] == sf("customer_complete") and "_auth_user_id" not in client.session
    assert client.get(reverse("owner:dashboard")).status_code == 302
    assert get_user_model().objects.count() == 1 and Customer.objects.get().email == "own@example.com"
    assert not owner.socialaccount_set.exists()


def test_google_shopper_refuses_unverified_email(client, store, google):
    r = google_round_trip(client, sf("google_start"), profile("new@example.com", "N", verified=False))
    assert r["Location"] == sf("customer_login")
    assert not Customer.objects.filter(email="new@example.com").exists()


def test_google_owner_signup_needs_setup_before_the_owner_area(client, store, google):
    from catalog.models import Business

    r = google_round_trip(client, reverse("accounts:google"), profile("shop@example.com", "Ana Cruz"))
    assert r["Location"] == reverse("accounts:continue")
    user = get_user_model().objects.get(email="shop@example.com")
    assert user.groups.filter(name="Owner").exists() and not user.has_usable_password()
    assert not Business.objects.filter(owner=user).exists()
    assert SocialAccount.objects.filter(user=user, provider="google").exists()
    # Until the set-up pop-up is finished the owner area is closed, never the original store.
    assert client.get(reverse("owner:dashboard"))["Location"] == reverse("accounts:setup")


def test_google_owner_login_links_existing_owner(client, store, google):
    from catalog.models import Business

    User = get_user_model()
    owner = User.objects.create_user("boss@example.com", "boss@example.com", PW)
    owner.groups.add(Group.objects.get_or_create(name="Owner")[0])
    Business.objects.create(owner=owner, name="Boss", slug="boss")
    owner.set_password(PW)
    owner.save()
    r = google_round_trip(client, reverse("accounts:google"), profile("boss@example.com", "Boss"))
    assert r["Location"] == reverse("accounts:continue")
    assert client.get(r["Location"])["Location"] == reverse("owner:dashboard")
    assert User.objects.filter(email="boss@example.com").count() == 1
    assert Business.objects.filter(owner=owner).count() == 1


def test_google_owner_with_a_shoppers_email_makes_a_separate_owner(client, store, google):
    signup(client)
    client.post(sf("customer_logout"))
    r = google_round_trip(client, reverse("accounts:google"), profile("mia@example.com", "Mia"))
    assert r["Location"] == reverse("accounts:continue")
    assert get_user_model().objects.get(email="mia@example.com").groups.filter(name="Owner").exists()
    assert Customer.objects.filter(email="mia@example.com").count() == 1  # shopper untouched


def test_google_owner_button_refuses_a_non_owner_user(client, store, google):
    get_user_model().objects.create_user("plain@example.com", "plain@example.com", PW)
    r = google_round_trip(client, reverse("accounts:google"), profile("plain@example.com", "P"))
    assert r["Location"] == reverse("owner:login") and "_auth_user_id" not in client.session


def test_allauth_password_signup_is_closed(client, store):
    assert client.get("/accounts/signup/")["Location"] == reverse("accounts:signup")
    assert client.get("/accounts/login/")["Location"] == reverse("owner:login")


def test_no_top_strip_and_footer_cta(client, store):
    html = client.get(sf("home")).content.decode()
    assert "sf-topbar" not in html and "sf-account-links" not in html
    assert "Want a store website like this?" in html and 'target="_blank"' in html
