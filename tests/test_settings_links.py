"""Settings rename, the single Facebook / Messenger link, and no WhatsApp / Viber."""

import importlib

import pytest
from django.apps import apps
from django.urls import reverse

from catalog.models import Business
from tests.test_shelffolio import make_business

pytestmark = pytest.mark.django_db


@pytest.fixture
def shop(client):
    business = make_business("Links Shop", "l@example.com")
    business.is_published = True
    business.save()
    client.force_login(business.owner)
    return business


def test_sidebar_and_pages_say_settings(client, shop):
    page = client.get(reverse("owner:dashboard")).content.decode()
    assert ">Settings<" in page.replace("</span>", "<") and ">Account<" not in page.replace("</span>", "<")
    for name in ("account_details", "account_credentials", "account_preferences"):
        html = client.get(reverse(f"owner:{name}")).content.decode()
        assert "<title>Settings:" in html or "Settings: " in html
        assert "Account Details" in html and "Account Credentials" in html and "Preferences" in html


def test_one_field_saves_and_gives_facebook_and_messenger_links(client, shop):
    page = client.get(reverse("owner:account_details")).content.decode()
    assert "Facebook / Messenger profile link" in page
    for gone in ("whatsapp_number", "viber_number", "messenger_handle", "WhatsApp", "Viber"):
        assert gone not in page
    client.post(reverse("owner:account_details"), {"facebook_page": "@linksshop"})
    shop.refresh_from_db()
    assert shop.facebook_page == "linksshop"
    assert ("Messenger", "https://m.me/linksshop") in shop.contact_links
    assert ("Facebook", "https://www.facebook.com/linksshop") in shop.contact_links
    labels = [label for label, _ in shop.contact_links]
    assert "WhatsApp" not in labels and "Viber" not in labels


def test_bad_link_gets_a_friendly_error(client, shop):
    r = client.post(reverse("owner:account_details"), {"facebook_page": "bad name!!"})
    assert r.status_code == 200 and "Paste the link to your Facebook profile" in r.content.decode()


def test_old_whatsapp_and_viber_values_never_show(client, shop):
    Business.objects.filter(pk=shop.pk).update(whatsapp_number="639173927655", viber_number="639173927655",
                                               facebook_page="linksshop")
    html = client.get(reverse("storefront:home", args=[shop.slug])).content.decode()
    assert "wa.me" not in html and "viber://" not in html and "https://m.me/linksshop" in html


def test_migration_copies_messenger_only_when_facebook_is_empty():
    mod = importlib.import_module("catalog.migrations.0018_merge_facebook_messenger")
    a = Business.objects.create(name="A", slug="a", facebook_page="", messenger_handle="onlymessenger")
    b = Business.objects.create(name="B", slug="b", facebook_page="keepme", messenger_handle="other")
    c = Business.objects.create(name="C", slug="c", facebook_page="", messenger_handle="")
    mod.merge_messenger_into_facebook(apps, None)
    for biz in (a, b, c):
        biz.refresh_from_db()
    assert a.facebook_page == "onlymessenger" and a.messenger_handle == "onlymessenger"
    assert b.facebook_page == "keepme" and b.messenger_handle == "other"
    assert c.facebook_page == ""
