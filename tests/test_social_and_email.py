"""The Gmail email status, and that automatic Messenger is gone."""

import pytest
from django.core import mail
from django.urls import reverse

from orders import channels
from tests.test_shelffolio import make_business

pytestmark = pytest.mark.django_db


def test_instagram_icon_comes_only_from_a_pasted_link(client):
    business = make_business("No Ig", "noig@example.com")
    business.is_published = True
    business.save()
    client.force_login(business.owner)
    assert "Instagram" not in dict(business.contact_links)
    assert b"Message me on" not in client.get(reverse("owner:account_preferences")).content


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
