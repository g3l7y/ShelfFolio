import re

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.template.loader import render_to_string
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from helpers import sf

from catalog.models import Category, Product, Variant

User = get_user_model()
STRONG = "Tr0ub4dor&3-horse-battery"  # test-only value


@pytest.fixture
def shop(db, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    cat = Category.objects.create(name="PAPER", slug="paper")
    for i in range(30):
        p = Product.objects.create(name=f"PAPER {i}", slug=f"paper-{i}", category=cat)
        Variant.objects.create(product=p, variant_name="A", pack_unit="1 PC", source_name=f"P{i}")
        Variant.objects.create(product=p, variant_name="B", pack_unit="1 PC", source_name=f"Q{i}")
    call_command("generate_illustrations")
    return cat


# ------------------------------------------------------------ error pages


def test_unknown_page_shows_friendly_404_with_shop_name(client, db, settings):
    settings.DEBUG = False
    response = client.get(sf("product_detail", "does-not-exist"))
    assert response.status_code == 404
    html = response.content.decode()
    assert "Can't Find That Page" in html and "Emel James Store" in html


def test_logged_in_customer_gets_a_friendly_403(client, db):
    User.objects.create_user("cust", password=STRONG)
    client.login(username="cust", password=STRONG)
    response = client.get(reverse("owner:dashboard"))
    assert response.status_code == 403
    assert "only for the store owner" in response.content.decode()


def test_500_and_400_pages_stand_alone_without_a_database():
    for name in ("500.html", "400.html"):
        html = render_to_string(name)
        assert "<html" in html and "Back to the shop" in html and "{%" not in html


# ------------------------------------------------------------ accessibility basics


def test_pages_have_language_skip_link_landmarks_and_alt_text(client, shop):
    for url in (sf("home"), sf("shop"), sf("product_detail", "paper-1")):
        html = client.get(url).content.decode()
        assert '<html lang="en">' in html
        assert 'href="#main"' in html and 'id="main"' in html
        assert "<h1" in html
        for tag in re.findall(r"<img[^>]*>", html):
            assert re.search(r'alt="[^"]+"', tag), tag
        # every text/search input is labelled
        for field_id in re.findall(r'<input[^>]*id="([^"]+)"[^>]*type="(?:search|text)"', html):
            assert f'for="{field_id}"' in html


def test_product_pictures_lazy_load_and_have_dimensions(client, shop):
    html = client.get(sf("shop")).content.decode()
    tags = re.findall(r"<img[^>]*thumbs[^>]*>", html)
    assert tags
    assert all('loading="lazy"' in t and "width=" in t and "height=" in t for t in tags)


# ------------------------------------------------------------ performance


def test_page_query_counts_do_not_grow_with_the_number_of_products(client, shop):
    for url in (sf("home"), sf("shop"), sf("category", "paper")):
        client.get(url)
        with CaptureQueriesContext(connection) as q:
            assert client.get(url).status_code == 200
        assert len(q) <= 8, (url, len(q))
    with CaptureQueriesContext(connection) as q:
        client.get(sf("product_detail", "paper-3"))
    assert len(q) <= 6


def test_footer_and_meta_are_present(client, shop):
    html = client.get(sf("home")).content.decode()
    assert 'name="description"' in html and "Prices may change" in html
