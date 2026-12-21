"""Owners manage categories and their store page text on the site."""

import pytest
from django.contrib.auth.models import Group, User
from django.urls import reverse
from helpers import sf

from catalog.models import Business, Category, Product

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner(client):
    user = User.objects.create_user("boss", password="Sup3r-secret-pass")
    user.groups.add(Group.objects.get_or_create(name="Owner")[0])
    client.force_login(user)
    return client


def make(name, order):
    return Category.objects.create(name=name, slug=name.lower(), sort_order=order)


def post(client, route, pk, **data):
    return client.post(reverse(f"owner:{route}", args=[pk]), data)


def test_add_rename_and_move(owner):
    paper, pens = make("PAPER", 1), make("PENS", 2)
    owner.post(reverse("owner:categories"), {"name": " ART  "})
    owner.post(reverse("owner:categories"), {"name": "art"})  # already used
    assert Category.objects.filter(name__iexact="art").count() == 1
    post(owner, "category_rename", paper.pk, name="BOND PAPER")
    post(owner, "category_move", pens.pk, direction="up")
    assert [c.name for c in Category.objects.all()] == ["PENS", "BOND PAPER", "ART"]
    assert Category.objects.get(pk=paper.pk).slug == "paper"
    assert "BOND PAPER" in owner.get(reverse("owner:categories")).content.decode()


def test_delete_moves_products_first(owner):
    paper, pens = make("PAPER", 1), make("PENS", 2)
    product = Product.objects.create(name="BOND", slug="bond", category=paper)
    post(owner, "category_delete", paper.pk)
    assert Category.objects.filter(pk=paper.pk).exists()
    post(owner, "category_delete", paper.pk, move_to=str(pens.pk))
    assert not Category.objects.filter(pk=paper.pk).exists()
    product.refresh_from_db()
    assert product.category_id == pens.pk


def test_cannot_touch_another_stores_category(owner):
    other = Business.objects.create(name="Other", slug="other")
    theirs = Category.objects.create(business=other, name="X", slug="x")
    assert post(owner, "category_rename", theirs.pk, name="Y").status_code == 404
    assert post(owner, "category_delete", theirs.pk).status_code == 404


def test_store_page_text_is_editable(owner):
    Business.default()
    owner.post(
        reverse("owner:account_details"),
        {"headline": "Paper for all", "intro": "We sell paper.", "open_hours": "9-5",
         "business_type": "ecommerce", "facebook_page": ""},
    )
    html = owner.get(sf("home")).content.decode()
    assert "Paper for all" in html and "We sell paper." in html and "Open 9-5." in html
    assert Business.default().business_type == "ecommerce"
