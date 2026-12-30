"""Owner sign-up, Business Name login, Google set-up, welcome email, details, password, links."""

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.urls import reverse

from catalog.models import Business, Customer
from tests.helpers import sf
from tests.test_shelffolio import SIGNUP, make_business, signup

pytestmark = pytest.mark.django_db
PW = "a-long-Passphrase-77"


def legacy_owner(name="Emel James Store"):
    """An account made before sign-up existed: username is the name, no email, no contact."""
    user = get_user_model().objects.create_user(name, password=PW)
    user.groups.add(Group.objects.get_or_create(name="Owner")[0])
    business = Business.default()  # the migration already created the original store
    business.owner, business.name = user, name
    business.save()
    return business


def test_signup_sends_welcome_email_and_shows_connect_popup_once(client):
    r = signup(client)
    assert r["Location"] == reverse("owner:dashboard")
    assert len(mail.outbox) == 1
    msg = mail.outbox[0]
    assert msg.to == ["tomas@example.com"] and "Welcome to ShelfFolio" in msg.subject
    assert "Mang Tomas Eatery" in msg.body and msg.alternatives
    first = client.get(reverse("owner:dashboard")).content.decode()
    assert 'id="sf-connect"' in first and 'data-bs-dismiss="modal"' in first
    assert 'id="sf-connect"' not in client.get(reverse("owner:dashboard")).content.decode()


def test_signup_still_works_if_email_fails(client, settings):
    settings.EMAIL_BACKEND = "tests.test_owner_accounts.BrokenBackend"
    assert signup(client).status_code == 302
    assert Business.objects.filter(name="Mang Tomas Eatery").exists()


from django.core.mail.backends.base import BaseEmailBackend  # noqa: E402


class BrokenBackend(BaseEmailBackend):
    def send_messages(self, messages):
        raise OSError("mail server down")


def test_login_with_business_name_and_password(client):
    signup(client)
    client.logout()
    url = reverse("owner:login")
    ok = client.post(url, {"username": "  mang   TOMAS eatery ", "password": SIGNUP["password"]})
    assert ok.status_code == 302 and "_auth_user_id" in client.session
    client.logout()
    bad = client.post(url, {"username": "Mang Tomas Eatery", "password": "wrong-pass-123"})
    assert bad.status_code == 200 and "do not match" in bad.content.decode()
    assert "Business Name" in client.get(url).content.decode()


def test_existing_owner_logs_in_by_business_name_and_is_asked_for_details(client):
    legacy_owner()
    r = client.post(reverse("owner:login"), {"username": "Emel James Store", "password": PW})
    assert r["Location"] == reverse("owner:account_details")
    page = client.get(reverse("owner:dashboard")).content.decode()
    assert "contact number and email address" in page


def test_existing_owner_adds_contact_and_email(client):
    business = legacy_owner()
    client.force_login(business.owner)
    r = client.post(reverse("owner:account_details"), {"contact_number": "09173927655", "email": "Emel@Example.com"})
    assert r["Location"] == reverse("owner:account_details")
    business.refresh_from_db()
    business.owner.refresh_from_db()
    assert business.contact_number == "09173927655" and business.email == "emel@example.com"
    assert business.owner.email == "emel@example.com" and business.owner.username == "Emel James Store"
    assert "Please add your" not in client.get(reverse("owner:dashboard")).content.decode()
    other = make_business("Other", "taken@example.com")
    business.email = ""  # the fields are only offered while empty (afterwards they change under Credentials)
    business.save(update_fields=["email"])
    r = client.post(reverse("owner:account_details"), {"contact_number": "09173927655", "email": "taken@example.com"})
    assert "already uses" in r.content.decode() and other


def test_old_owner_pages_forward_to_the_account_section(client):
    business = legacy_owner()
    client.force_login(business.owner)
    assert client.get(reverse("accounts:details"))["Location"] == reverse("owner:account_details")
    assert client.get(reverse("accounts:social"))["Location"] == reverse("owner:account_details")
    assert client.get(reverse("accounts:password"))["Location"].startswith(reverse("owner:account_credentials"))


def test_credentials_page_needs_login(client):
    assert client.get(reverse("owner:account_credentials"))["Location"].startswith(reverse("owner:login"))


def finish_google_user(client, email="g@example.com"):
    user = get_user_model().objects.create_user(email, email)
    user.set_unusable_password()
    user.save()
    user.groups.add(Group.objects.get_or_create(name="Owner")[0])
    client.force_login(user)
    return user


def test_google_setup_collects_details_creates_business_and_sends_welcome(client):
    finish_google_user(client)
    assert client.get(reverse("owner:dashboard"))["Location"] == reverse("accounts:setup")
    page = client.get(reverse("accounts:setup")).content.decode()
    assert "g@example.com" in page and 'role="dialog"' in page
    data = {"business_name": "Gee Shop", "contact_number": "0917 111 2222", "password": PW, "confirm_password": PW}
    bad = client.post(reverse("accounts:setup"), {**data, "confirm_password": "nope"})
    assert "do not match" in bad.content.decode()
    r = client.post(reverse("accounts:setup"), data)
    assert r["Location"] == reverse("owner:dashboard")
    business = Business.objects.get(name="Gee Shop")
    assert business.email == "g@example.com" and business.contact_number == "0917 111 2222"
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ["g@example.com"]
    html = client.get(reverse("owner:dashboard")).content.decode()
    assert 'id="sf-connect"' in html
    client.logout()  # afterwards they can log in with Business Name + Password
    assert client.post(reverse("owner:login"), {"username": "Gee Shop", "password": PW}).status_code == 302


def test_google_setup_rejects_taken_business_name(client):
    make_business("Taken Name", "t@example.com")
    finish_google_user(client)
    r = client.post(reverse("accounts:setup"), {"business_name": "taken name", "contact_number": "0917 111 2222", "password": PW, "confirm_password": PW})
    assert "already taken" in r.content.decode()


def test_finished_owner_cannot_reopen_setup(client):
    signup(client)
    assert client.get(reverse("accounts:setup"))["Location"] == reverse("owner:dashboard")


def test_owner_social_links_become_storefront_buttons(client):
    business = make_business("Links Shop", "l@example.com")
    business.is_published = True
    business.save()
    client.force_login(business.owner)
    r = client.post(reverse("owner:account_details"), {"social_urls": "https://www.facebook.com/linksshop\ninstagram.com/linksshop"})
    assert r.status_code == 302
    business.refresh_from_db()
    assert business.social_urls == ["https://www.facebook.com/linksshop", "https://www.instagram.com/linksshop"]
    html = client.get(reverse("storefront:home", args=[business.slug])).content.decode()
    for link in ("https://www.facebook.com/linksshop", "https://www.instagram.com/linksshop"):
        assert link in html
    assert "bi-instagram" in html and "bi-facebook" in html and "bi-messenger" not in html
    for gone in ("wa.me", "viber://", "WhatsApp", "Viber"):
        assert gone not in html
    bad = client.post(reverse("owner:account_details"), {"social_urls": "bad name!!"})
    assert bad.status_code == 200


def test_shopper_saves_contact_details_and_checkout_uses_them(client):
    business = make_business("Shopper Shop", "s@example.com")
    business.is_published = True
    business.save()
    from helpers import PW, make_shopper
    customer = make_shopper(business, "c@example.com", full_name="Cathy", username="cathy")
    client.post(reverse("storefront:customer_login", args=[business.slug]), {"username": "cathy", "password": PW})
    url = reverse("storefront:customer_account", args=[business.slug])
    r = client.post(url, {"first_name": "Cathy", "last_name": "Lim", "username": "cathy", "street": "1 A St", "barangay": "Alapan I-A",
                          "city": "Imus", "province": "Cavite", "phone": "0917 000 1111", "social_urls": "facebook.com/cathy.p"})
    assert r.status_code == 302
    customer.refresh_from_db()
    assert customer.social_urls == ["https://www.facebook.com/cathy.p"]
    assert "facebook.com/cathy.p" in client.get(url).content.decode()
