"""The shop name comes from the business record; the footer text from settings."""

from helpers import sf
import pytest

pytestmark = pytest.mark.django_db


def test_home_shows_shop_name(client):
    from catalog.models import Business

    Business.objects.filter(pk=Business.default().pk).update(name="Test Shop Name")
    html = client.get(sf("home")).content.decode()
    assert "Test Shop Name" in html
    assert "<title>Home | Test Shop Name</title>" in html


def test_footer_shows_open_hours(client, settings):
    settings.OPEN_HOURS = "8am-6pm"
    assert "Open 8am-6pm" in client.get(sf("home")).content.decode()


def test_footer_has_price_change_note(client):
    assert "Prices may change" in client.get(sf("home")).content.decode()
