import csv
import io
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse

from helpers import sf

from catalog.models import Category, Product, Variant
from dashboard.permissions import OWNER_GROUP

pytestmark = pytest.mark.django_db
User = get_user_model()
STRONG = "Tr0ub4dor&3-horse-battery"  # test-only value


@pytest.fixture
def data():
    cat = Category.objects.create(name="PAPER", slug="paper", sort_order=1)
    p = Product.objects.create(name="BOND PAPER", slug="bond-paper", category=cat)
    ream = Variant.objects.create(
        product=p, pack_unit="1 REAM", contents="500 SHEETS", pack_price=Decimal("1050.00")
    )
    case = Variant.objects.create(product=p, pack_unit="1 CASE", contents="10 REAMS")  # no price
    oos = Variant.objects.create(
        product=p, pack_unit="1 BOX", contents="5 PCS", pack_price=Decimal("5.00"), in_stock=False
    )
    review = Variant.objects.create(
        product=p, pack_unit="1 PAD", pack_price=Decimal("9.00"), needs_review=True,
        internal_note="Handwritten row",
    )  # fmt: skip
    return {"cat": cat, "p": p, "ream": ream, "case": case, "oos": oos, "review": review}


@pytest.fixture
def owner_client(client):
    user = User.objects.create_user("boss", password=STRONG)
    user.groups.add(Group.objects.get_or_create(name=OWNER_GROUP)[0])
    client.force_login(user)
    return client


@pytest.fixture
def other_client(client):
    """A logged-in user who is NOT the owner (for example a future customer account)."""
    client.force_login(User.objects.create_user("customer", password=STRONG))
    return client


def owner_urls(d):
    p, v = d["p"].pk, d["ream"].pk
    return [
        ("get", reverse("owner:dashboard")),
        ("get", reverse("owner:products")),
        ("get", reverse("owner:product_add")),
        ("get", reverse("owner:product_edit", args=[p])),
        ("get", reverse("owner:product_remove", args=[p])),
        ("get", reverse("owner:variant_remove", args=[v])),
        ("get", reverse("owner:out_of_stock")),
        ("get", reverse("owner:no_price")),
        ("get", reverse("owner:needs_review")),
        ("get", reverse("owner:no_picture")),
        ("get", reverse("owner:removed")),
        ("get", reverse("owner:recent")),
        ("get", reverse("owner:export_csv")),
        ("get", reverse("owner:import_report")),
        ("post", reverse("owner:product_remove", args=[p])),
        ("post", reverse("owner:product_restore", args=[p])),
        ("post", reverse("owner:product_delete", args=[p])),
        ("post", reverse("owner:variant_remove", args=[v])),
        ("post", reverse("owner:stock_set", args=[d["oos"].pk])),
        ("post", reverse("owner:save_price", args=[d["case"].pk])),
        ("post", reverse("owner:review_done", args=[d["review"].pk])),
    ]


# ------------------------------------------------------------ permissions


def test_anonymous_is_sent_to_login_for_every_owner_url(client, data):
    for method, url in owner_urls(data):
        response = getattr(client, method)(url)
        assert response.status_code == 302, url
        assert response["Location"].startswith(reverse("owner:login")), url
    # nothing was changed by the anonymous POSTs
    assert Product.objects.get(pk=data["p"].pk).is_active
    assert Variant.objects.get(pk=data["oos"].pk).in_stock is False
    assert Variant.objects.get(pk=data["case"].pk).pack_price is None


def test_non_owner_user_gets_403_for_every_owner_url(other_client, data):
    for method, url in owner_urls(data):
        assert getattr(other_client, method)(url).status_code == 403, url
    assert Product.objects.get(pk=data["p"].pk).is_active
    assert Variant.objects.get(pk=data["case"].pk).pack_price is None


def test_owner_can_open_every_owner_page(owner_client, data):
    for method, url in owner_urls(data):
        if method == "get":
            assert owner_client.get(url).status_code == 200, url


def test_staff_flag_alone_does_not_make_an_owner(client, data):
    client.force_login(User.objects.create_user("staffer", password=STRONG, is_staff=True))
    assert client.get(reverse("owner:dashboard")).status_code == 403


def test_non_owner_cannot_log_in_through_owner_login(client):
    User.objects.create_user("customer", password=STRONG)
    response = client.post(reverse("owner:login"), {"username": "customer", "password": STRONG})
    assert response.status_code == 200
    assert "_auth_user_id" not in client.session


def test_wrong_password_rejected_and_owner_login_works(client):
    user = User.objects.create_user("boss", password=STRONG)
    user.groups.add(Group.objects.get_or_create(name=OWNER_GROUP)[0])
    bad = client.post(reverse("owner:login"), {"username": "boss", "password": "nope"})
    assert bad.status_code == 200 and "_auth_user_id" not in client.session
    ok = client.post(reverse("owner:login"), {"username": "boss", "password": STRONG})
    assert ok.status_code == 302 and ok["Location"] == reverse("owner:dashboard")


def test_logout_needs_post(owner_client):
    assert owner_client.get(reverse("owner:logout")).status_code == 405
    assert owner_client.post(reverse("owner:logout")).status_code == 302
    assert owner_client.get(reverse("owner:dashboard")).status_code == 302


def test_post_without_csrf_token_is_rejected(data):
    from django.test import Client

    c = Client(enforce_csrf_checks=True)
    user = User.objects.create_user("boss", password=STRONG)
    user.groups.add(Group.objects.get_or_create(name=OWNER_GROUP)[0])
    c.force_login(user)
    assert c.post(reverse("owner:stock_set", args=[data["oos"].pk]), {"level": "normal"}).status_code == 403
    assert Variant.objects.get(pk=data["oos"].pk).in_stock is False


def test_customers_cannot_see_owner_pages_in_the_shop(client, data):
    assert "/owner/" not in client.get(sf("home")).content.decode()


# ------------------------------------------------------------ create_owner


def test_create_owner_needs_env_password(settings):
    settings.OWNER_USERNAME, settings.OWNER_PASSWORD = "", ""
    with pytest.raises(CommandError):
        call_command("create_owner")


def test_create_owner_rejects_weak_password(settings):
    settings.OWNER_USERNAME, settings.OWNER_PASSWORD = "boss", "password123"
    with pytest.raises(CommandError):
        call_command("create_owner")
    assert not User.objects.filter(username="boss").exists()


def test_create_owner_makes_owner_with_hashed_password(settings):
    settings.OWNER_USERNAME, settings.OWNER_PASSWORD = "boss", STRONG
    call_command("create_owner")
    user = User.objects.get(username="boss")
    assert user.groups.filter(name=OWNER_GROUP).exists()
    assert user.password != STRONG and user.check_password(STRONG)
    assert not user.is_staff and not user.is_superuser
    with pytest.raises(CommandError):  # second run does not silently change anything
        call_command("create_owner")


# ------------------------------------------------------------ products and variants


def test_add_product_creates_slug_and_redirects_to_edit(owner_client, data):
    response = owner_client.post(
        reverse("owner:product_add"),
        {"name": "  New   Thing ", "category": data["cat"].pk, "brand": "", "description": ""},
    )
    p = Product.objects.get(name="New Thing")
    assert response["Location"] == reverse("owner:product_edit", args=[p.pk])
    assert p.slug == "new-thing" and p.brand is None


def test_duplicate_product_name_in_category_is_rejected(owner_client, data):
    response = owner_client.post(
        reverse("owner:product_add"),
        {"name": "BOND PAPER", "category": data["cat"].pk, "brand": "", "description": ""},
    )
    assert response.status_code == 200
    assert Product.objects.filter(name="BOND PAPER").count() == 1


def formset_post(d, **overrides):
    """Builds the POST body for the product edit page (existing variants + one blank row)."""
    variants = list(d["p"].variants.filter(is_active=True).order_by("pk"))
    body = {
        "name": d["p"].name, "category": d["cat"].pk, "brand": "", "description": "",
        "variants-TOTAL_FORMS": str(len(variants) + 1),
        "variants-INITIAL_FORMS": str(len(variants)),
        "variants-MIN_NUM_FORMS": "0", "variants-MAX_NUM_FORMS": "1000",
    }  # fmt: skip
    for i, v in enumerate(variants):
        body.update(
            {
                f"variants-{i}-id": v.pk, f"variants-{i}-product": d["p"].pk,
                f"variants-{i}-pack_unit": v.pack_unit, f"variants-{i}-contents": v.contents,
                f"variants-{i}-pieces_per_pack": v.pieces_per_pack or "",
                f"variants-{i}-pack_price": v.pack_price if v.pack_price is not None else "",
                f"variants-{i}-piece_price": v.piece_price if v.piece_price is not None else "",
                f"variants-{i}-stock_qty": v.stock_qty if v.stock_qty is not None else "",
                f"variants-{i}-internal_note": v.internal_note,
            }
        )  # fmt: skip
        if v.in_stock:
            body[f"variants-{i}-in_stock"] = "on"
        if v.needs_review:
            body[f"variants-{i}-needs_review"] = "on"
    n = len(variants)
    body.update({f"variants-{n}-product": d["p"].pk, f"variants-{n}-in_stock": "on"})
    body.update(overrides)
    return body, variants


def test_edit_prices_inline_and_keep_blank_prices_blank(owner_client, data):
    body, variants = formset_post(data)
    idx = {v.pk: i for i, v in enumerate(variants)}
    body[f"variants-{idx[data['ream'].pk]}-pack_price"] = "1100.50"
    response = owner_client.post(reverse("owner:product_edit", args=[data["p"].pk]), body)
    assert response.status_code == 302
    assert Variant.objects.get(pk=data["ream"].pk).pack_price == Decimal("1100.50")
    assert Variant.objects.get(pk=data["case"].pk).pack_price is None  # still blank, not 0


def test_zero_price_is_rejected(owner_client, data):
    body, variants = formset_post(data)
    idx = {v.pk: i for i, v in enumerate(variants)}
    body[f"variants-{idx[data['ream'].pk]}-pack_price"] = "0"
    response = owner_client.post(reverse("owner:product_edit", args=[data["p"].pk]), body)
    assert response.status_code == 200
    assert Variant.objects.get(pk=data["ream"].pk).pack_price == Decimal("1050.00")


def test_add_variant_through_blank_row_and_blank_price_allowed(owner_client, data):
    body, variants = formset_post(data)
    n = len(variants)
    body.update({f"variants-{n}-pack_unit": "1 BAG", f"variants-{n}-contents": "50 PCS"})
    assert (
        owner_client.post(reverse("owner:product_edit", args=[data["p"].pk]), body).status_code
        == 302
    )
    new = Variant.objects.get(pack_unit="1 BAG")
    assert new.pack_price is None and new.in_stock is True


def test_variant_remove_needs_confirmation_then_soft_removes(owner_client, data):
    url = reverse("owner:variant_remove", args=[data["ream"].pk])
    assert "Remove variant" in owner_client.get(url).content.decode()
    assert Variant.objects.get(pk=data["ream"].pk).is_active  # GET changed nothing
    owner_client.post(url)
    v = Variant.objects.get(pk=data["ream"].pk)
    assert not v.is_active and v.removed_at
    assert (
        "1 REAM"
        not in owner_client.get(sf("product_detail", "bond-paper")).content.decode()
    )
    owner_client.post(reverse("owner:variant_restore", args=[v.pk]))
    assert Variant.objects.get(pk=v.pk).is_active


def test_product_soft_remove_restore_and_hard_delete_flow(owner_client, data):
    pk = data["p"].pk
    assert owner_client.get(reverse("owner:product_remove", args=[pk])).status_code == 200
    assert Product.objects.get(pk=pk).is_active  # confirmation page changed nothing
    owner_client.post(reverse("owner:product_remove", args=[pk]))
    assert not Product.objects.get(pk=pk).is_active
    assert client_404(owner_client, sf("product_detail", "bond-paper"))
    assert "BOND PAPER" in owner_client.get(reverse("owner:removed")).content.decode()
    owner_client.post(reverse("owner:product_restore", args=[pk]))
    assert Product.objects.get(pk=pk).is_active
    # hard delete only works on a removed product, and only after a POST confirmation
    assert owner_client.post(reverse("owner:product_delete", args=[pk])).status_code == 404
    owner_client.post(reverse("owner:product_remove", args=[pk]))
    assert owner_client.get(reverse("owner:product_delete", args=[pk])).status_code == 200
    assert Product.objects.filter(pk=pk).exists()
    owner_client.post(reverse("owner:product_delete", args=[pk]))
    assert not Product.objects.filter(pk=pk).exists()


def client_404(client, url):
    return client.get(url).status_code == 404


# ------------------------------------------------------------ work lists


def test_out_of_stock_list_count_search_and_restock(owner_client, data):
    html = owner_client.get(reverse("owner:out_of_stock")).content.decode()
    assert "1 BOX" in html and "1 REAM" not in html
    assert 'id="count-out">1<' in html
    assert "1 BOX" in owner_client.get(reverse("owner:out_of_stock") + "?q=bond").content.decode()
    assert (
        "1 BOX" not in owner_client.get(reverse("owner:out_of_stock") + "?q=zzz").content.decode()
    )
    owner_client.post(reverse("owner:stock_set", args=[data["oos"].pk]), {"level": "normal"})
    assert Variant.objects.get(pk=data["oos"].pk).in_stock
    row = f'id="row-{data["oos"].pk}"'
    assert row not in owner_client.get(reverse("owner:out_of_stock")).content.decode()


def test_zero_quantity_counts_as_out_of_stock_and_restock_fixes_it(owner_client, data):
    v = data["ream"]
    v.stock_qty = 0
    v.save()
    assert "1 REAM" in owner_client.get(reverse("owner:out_of_stock")).content.decode()
    owner_client.post(reverse("owner:stock_set", args=[v.pk]), {"level": "normal"})
    v.refresh_from_db()
    assert v.stock_qty is None and not v.is_out_of_stock


def test_no_price_list_inline_entry_removes_row(owner_client, data):
    html = owner_client.get(reverse("owner:no_price")).content.decode()
    assert "1 CASE" in html and 'id="count">1<' in html
    url = reverse("owner:save_price", args=[data["case"].pk])
    owner_client.post(url, {"pack_price": "0"})
    assert Variant.objects.get(pk=data["case"].pk).pack_price is None  # zero refused
    owner_client.post(url, {"pack_price": "abc"})
    assert Variant.objects.get(pk=data["case"].pk).pack_price is None
    owner_client.post(url, {"pack_price": "9500.00", "piece_price": "950.00"})
    v = Variant.objects.get(pk=data["case"].pk)
    assert v.pack_price == Decimal("9500.00") and v.piece_price == Decimal("950.00")
    assert "1 CASE" not in owner_client.get(reverse("owner:no_price")).content.decode()


def test_no_price_htmx_error_and_success(owner_client, data):
    url = reverse("owner:save_price", args=[data["case"].pk])
    assert owner_client.post(url, {"pack_price": "-5"}, HTTP_HX_REQUEST="true").status_code == 422
    ok = owner_client.post(url, {"pack_price": "12.50"}, HTTP_HX_REQUEST="true")
    assert ok.status_code == 200 and 'hx-swap-oob="true"' in ok.content.decode()


def test_needs_review_list_and_mark_reviewed(owner_client, data):
    html = owner_client.get(reverse("owner:needs_review")).content.decode()
    assert "1 PAD" in html and "Handwritten row" in html
    owner_client.post(reverse("owner:review_done", args=[data["review"].pk]))
    assert not Variant.objects.get(pk=data["review"].pk).needs_review
    assert "1 PAD" not in owner_client.get(reverse("owner:needs_review")).content.decode()


def test_no_picture_list(owner_client, data):
    assert "BOND PAPER" in owner_client.get(reverse("owner:no_picture")).content.decode()


def test_removed_products_do_not_appear_in_work_lists(owner_client, data):
    data["p"].soft_remove()
    assert "1 CASE" not in owner_client.get(reverse("owner:no_price")).content.decode()
    assert "1 BOX" not in owner_client.get(reverse("owner:out_of_stock")).content.decode()


def test_recently_changed_shows_only_edits(owner_client, data):
    assert "1 REAM" not in owner_client.get(reverse("owner:recent")).content.decode()
    Variant.objects.filter(pk=data["ream"].pk).update(
        created_at=data["ream"].created_at.replace(year=2020)
    )
    v = Variant.objects.get(pk=data["ream"].pk)
    v.pack_price = Decimal("1.00")
    v.save()
    assert "1 REAM" in owner_client.get(reverse("owner:recent")).content.decode()


def test_search_filter_sort_work_on_product_list(owner_client, data):
    other = Category.objects.create(name="PENS", slug="pens", sort_order=2)
    Product.objects.create(name="HBW PEN", slug="hbw-pen", category=other, brand="HBW")
    url = reverse("owner:products")
    assert "HBW PEN" in owner_client.get(url + "?q=hbw").content.decode()
    assert "BOND PAPER" not in owner_client.get(url + "?category=pens").content.decode()
    assert owner_client.get(url + "?sort=__bad__").status_code == 200


def test_export_csv_contents_and_safety(owner_client, data):
    Variant.objects.filter(pk=data["case"].pk).update(internal_note="=HYPERLINK(evil)")
    response = owner_client.get(reverse("owner:export_csv"))
    assert response["Content-Type"].startswith("text/csv")
    assert "attachment" in response["Content-Disposition"]
    text = response.content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert len(rows) == 4
    case = next(r for r in rows if r["pack_unit"] == "1 CASE")
    assert case["pack_price"] == ""  # blank stays blank in the export
    assert case["internal_note"].startswith("'=")  # formula neutralised
    assert "retail" not in text.lower()


def test_import_report_page(owner_client, data):
    assert (
        "No import has been run"
        in owner_client.get(reverse("owner:import_report")).content.decode()
    )
    from catalog.models import ImportRun

    ImportRun.objects.create(source_file="x.tsv", rows_read=5, warnings="line 3: odd")
    html = owner_client.get(reverse("owner:import_report")).content.decode()
    assert "x.tsv" in html and "line 3: odd" in html


def test_owner_pages_are_not_cached(owner_client, data):
    assert "no-store" in owner_client.get(reverse("owner:dashboard"))["Cache-Control"]
