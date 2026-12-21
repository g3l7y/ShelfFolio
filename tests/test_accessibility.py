"""Easier-to-use checks for older people: visible words beside icons, skip links, the text-size button and readable CSS."""
import re
from pathlib import Path

import pytest
from django.urls import reverse

from helpers import sf

from catalog.models import Business

pytestmark = pytest.mark.django_db
STATIC = Path(__file__).resolve().parent.parent / "static"


@pytest.fixture
def store():
    return Business.default()


def test_every_header_icon_has_a_visible_word(client, store):
    html = client.get(sf("home")).content.decode()
    header = html[html.index('<header class="sf-header"'): html.index("</header>")]
    for word in ("Cart", "My Orders", "Wishlist", "Notifications", "Account"):
        assert f">{word}<" in header, f"header icon needs the visible word {word}"


def test_storefront_has_skip_link_and_main_landmark_and_no_text_size_button(client, store):
    html = client.get(sf("home")).content.decode()
    assert 'href="#main"' in html and '<main id="main"' in html and 'lang="en"' in html
    assert "textsize" not in html and "sf-text" not in html


def test_owner_login_and_platform_pages_have_skip_link_and_no_text_size_button(client):
    for url in (reverse("owner:login"), reverse("accounts:landing"), reverse("accounts:signup")):
        html = client.get(url).content.decode()
        assert 'href="#main"' in html and 'id="main"' in html, url
        assert "textsize" not in html, url


@pytest.mark.parametrize("css", ["css/storefront.css", "css/shelffolio.css"])
def test_css_keeps_visible_focus_and_has_no_text_size_modes(css):
    text = (STATIC / css).read_text(encoding="utf8")
    layer = text[text.index("Accessibility layer"):]
    assert ":focus-visible" in layer and "outline: 3px" in layer
    assert "data-text" not in text and "sf-textsize" not in text
