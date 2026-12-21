"""@username links (personal accounts, no developer app) and the Gmail email status."""

import pytest
from django import forms
from django.core import mail
from django.urls import reverse

from accounts import handles
from orders import channels
from tests.test_shelffolio import make_business

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("typed,expected", [
    ("@mystore", "mystore"),
    ("mystore", "mystore"),
    ("https://www.facebook.com/mystore/", "mystore"),
    ("facebook.com/@mystore?ref=x", "mystore"),
    ("https://m.me/my.store", "my.store"),
    ("https://www.facebook.com/profile.php?id=100012345678901", "100012345678901"),
    ("  @ my store  ", "mystore"),
    ("", ""),
])
def test_facebook_normalised(typed, expected):
    assert handles.clean_facebook(typed) == expected


def test_instagram_is_gone(client):
    assert not hasattr(handles, "clean_instagram")
    business = make_business("No Ig", "noig@example.com")
    business.is_published = True
    business.save()
    client.force_login(business.owner)
    assert b"nstagram" not in client.get(reverse("owner:account_details")).content
    assert b"nstagram" not in client.get(reverse("owner:account_preferences")).content
    assert "Instagram" not in dict(business.contact_links)


def test_facebook_rejects_too_short():
    with pytest.raises(forms.ValidationError):
        handles.clean_facebook("@ab")


def test_owner_types_at_username_and_buttons_appear_on_store_and_order_page(client):
    business = make_business("At Shop", "at@example.com")
    business.is_published = True
    business.save()
    client.force_login(business.owner)
    r = client.post(reverse("owner:account_details"), {"facebook_page": "@atshop.ph"})
    assert r.status_code == 302
    business.refresh_from_db()
    assert business.facebook_page == "atshop.ph"
    links = dict(business.contact_links)
    assert links["Messenger"] == "https://m.me/atshop.ph"  # the one profile link powers both buttons
    assert links["Facebook"] == "https://www.facebook.com/atshop.ph"
    page = client.get(reverse("owner:account_details")).content.decode()
    assert "powers both your Facebook and Messenger buttons" in page
    assert "https://m.me/atshop.ph" in client.get(reverse("storefront:home", args=[business.slug])).content.decode()


def test_meta_rows_hidden_unless_configured(client, settings):
    business = make_business("Hide Shop", "h@example.com")
    client.force_login(business.owner)
    settings.META_PAGE_ACCESS_TOKEN = ""
    page = client.get(reverse("owner:account_preferences")).content.decode()
    assert "Message me on Messenger" not in page and "Message me on Instagram" not in page
    settings.META_PAGE_ACCESS_TOKEN = "tok"
    page = client.get(reverse("owner:account_preferences")).content.decode()
    assert "Message me on Messenger" in page


def test_email_status_is_honest(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
    settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD = "", ""
    assert channels.email_status()[0] == "off"
    settings.EMAIL_HOST_USER = "me@gmail.com"
    state, text = channels.email_status()
    assert state == "partial" and "app password" in text
    settings.EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    settings.EMAIL_HOST, settings.EMAIL_HOST_PASSWORD = "smtp.gmail.com", "abcdefghijklmnop"
    assert channels.email_status()[0] == "connected"


def test_order_settings_shows_email_not_connected_and_test_email_refuses(client, settings):
    business = make_business("Mail Shop", "m@example.com")
    client.force_login(business.owner)
    settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD = "me@gmail.com", ""
    page = client.get(reverse("owner:account_preferences")).content.decode()
    assert "not connected" in page and "NOT sent" in page
    r = client.post(reverse("owner:test_email"), follow=True)
    assert not mail.outbox and "app password" in r.content.decode()


def test_test_email_sends_when_connected(client, settings):
    business = make_business("Mail Shop 2", "m2@example.com")
    business.email = "m2@example.com"
    business.save()
    client.force_login(business.owner)
    settings.EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    settings.EMAIL_HOST, settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD = "smtp.gmail.com", "me@gmail.com", "pw"
    # swap in the in-memory outbox so nothing really leaves the computer
    from unittest import mock
    with mock.patch("django.core.mail.send_mail", return_value=1) as sm:
        client.post(reverse("owner:test_email"))
    assert sm.called


def test_facebook_app_links_that_are_not_a_profile_are_refused():
    for typed in ("https://www.facebook.com/share/1AbCdEfGh2/?mibextid=x", "m.facebook.com/share/p/1AbC/",
                  "https://www.facebook.com/groups/123456789"):
        with pytest.raises(forms.ValidationError):
            handles.clean_profile_link(typed)
    assert handles.clean_facebook("https://facebook.com/p/Ana-Store-61550000000000/") == "61550000000000"
