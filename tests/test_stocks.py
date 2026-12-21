"""Stocks: Normal / Low / Out levels, the two tabs, bulk toggles and the To Buy lists."""

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.urls import reverse

from catalog.models import Business, Category, Product, ToBuyItem, ToBuyList, Variant
from dashboard.permissions import OWNER_GROUP

pytestmark = pytest.mark.django_db
User = get_user_model()
JSON = {"HTTP_ACCEPT": "application/json"}


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()


@pytest.fixture
def shop():
    paper = Category.objects.create(name="PAPER", slug="paper", sort_order=1)
    pens = Category.objects.create(name="PENS", slug="pens", sort_order=2)
    bond = Product.objects.create(name="BOND PAPER", slug="bond-paper", category=paper)
    pen = Product.objects.create(name="BALLPEN", slug="ballpen", category=pens)
    return {
        "ream": Variant.objects.create(product=bond, variant_name="WHITE", pack_unit="1 REAM", pack_price=Decimal("100.00")),
        "box": Variant.objects.create(product=bond, variant_name="YELLOW", pack_unit="1 BOX", pack_price=Decimal("900.00")),
        "pen": Variant.objects.create(product=pen, pack_unit="12 PCS", pack_price=Decimal("60.00")),
    }


@pytest.fixture
def owner_client(client):
    group, _ = Group.objects.get_or_create(name=OWNER_GROUP)
    user = User.objects.create_user("boss", password="pw-12345-xyz")
    user.groups.add(group)
    client.force_login(user)
    return client


def page(client, name, *args, **query):
    url = reverse(name, args=list(args))
    if query:
        url += "?" + "&".join(f"{k}={v}" for k, v in query.items())
    return client.get(url).content.decode()


def level(variant):
    variant.refresh_from_db()
    return variant.stock_level


# ------------------------------------------------------------ the three levels


def test_a_new_variant_is_normal_and_levels_switch_cleanly(shop):
    v = shop["ream"]
    assert v.stock_level == "normal"
    v.set_stock_level("low")
    assert level(v) == "low" and v.in_stock and not v.is_out_of_stock
    v.set_stock_level("out")
    assert level(v) == "out" and not v.low_stock  # out of stock clears the low flag
    v.set_stock_level("normal")
    assert level(v) == "normal"


def test_normal_and_low_clear_a_tracked_quantity_of_zero(shop):
    v = shop["ream"]
    v.stock_qty = 0
    v.save()
    assert v.stock_level == "out"
    v.set_stock_level("low")
    v.refresh_from_db()
    assert v.stock_qty is None and v.stock_level == "low"


def test_a_low_item_stays_on_sale(shop):
    shop["ream"].set_stock_level("low")
    assert not Variant.objects.get(pk=shop["ream"].pk).is_out_of_stock
    assert shop["ream"] in Variant.objects.low_stock()
    assert shop["ream"] not in Variant.objects.out_of_stock()


def test_a_quantity_of_zero_is_out_not_low(shop):
    v = shop["ream"]
    v.low_stock = True
    v.stock_qty = 0
    v.save()
    assert v not in Variant.objects.low_stock() and v in Variant.objects.out_of_stock()


# ------------------------------------------------------------ the Stocks page


def test_stocks_page_has_two_tabs_and_the_menu_says_stocks(owner_client, shop):
    shop["ream"].set_stock_level("low")
    shop["box"].set_stock_level("out")
    html = page(owner_client, "owner:stocks")
    assert "Low Quantity Stocks" in html and "Out of Stock" in html
    assert "1 REAM" in html and "1 BOX" not in html and "12 PCS" not in html
    assert 'id="stk-all"' in html and "Select All" in html  # select-all checkbox
    assert 'name="ids"' in html  # a checkbox on every item
    menu = page(owner_client, "owner:dashboard")
    assert reverse("owner:stocks") in html and ">Stocks<" in menu
    out = page(owner_client, "owner:stocks", tab="out")
    assert "1 BOX" in out and "1 REAM" not in out
    assert "In-Stock" in out and 'id="stk-all"' in out


def test_old_out_of_stock_address_opens_the_out_tab(owner_client, shop):
    shop["box"].set_stock_level("out")
    html = page(owner_client, "owner:out_of_stock")
    assert "1 BOX" in html and "In-Stock" in html


def test_low_tab_has_a_three_way_toggle_with_low_in_the_middle(owner_client, shop):
    shop["ream"].set_stock_level("low")
    html = page(owner_client, "owner:stocks")
    i, j, k = html.index('value="normal" class="btn stk-norm"'), html.index('value="low" class="btn stk-low'), html.index('value="out" class="btn stk-out"')
    assert i < j < k
    assert "Normal Quantity" in html and "Low Quantity" in html


def test_toggling_moves_items_between_the_lists(owner_client, shop):
    ream = shop["ream"]
    ream.set_stock_level("low")
    url = reverse("owner:stock_set", args=[ream.pk])
    r = owner_client.post(url, {"level": "out"}, **JSON)
    assert r.json()["level"] == "out" and r.json()["counts"]["out"] == 1 and r.json()["counts"]["low"] == 0
    assert "1 REAM" not in page(owner_client, "owner:stocks")
    assert "1 REAM" in page(owner_client, "owner:stocks", tab="out")
    r = owner_client.post(url, {"level": "normal"}, **JSON)  # the In-Stock toggle
    assert r.json()["level"] == "normal" and not Variant.objects.get(pk=ream.pk).is_out_of_stock
    assert "1 REAM" not in page(owner_client, "owner:stocks", tab="out")
    owner_client.post(url, {"level": "low"}, **JSON)
    assert level(ream) == "low"


def test_toggle_rejects_a_bad_level_and_keeps_the_old_switch_working(owner_client, shop):
    url = reverse("owner:stock_set", args=[shop["ream"].pk])
    assert owner_client.post(url, {"level": "bogus"}, **JSON).status_code == 400
    owner_client.post(url, {"in_stock": "0"}, **JSON)
    assert level(shop["ream"]) == "out"
    owner_client.post(url, {"in_stock": "1"}, **JSON)
    assert level(shop["ream"]) == "normal"


def test_bulk_toggle_selected_items(owner_client, shop):
    for v in shop.values():
        v.set_stock_level("low")
    r = owner_client.post(reverse("owner:stock_bulk"), {"ids": [shop["ream"].pk, shop["box"].pk], "level": "out", "next": reverse("owner:stocks")})
    assert r.status_code == 302
    assert level(shop["ream"]) == "out" and level(shop["box"]) == "out" and level(shop["pen"]) == "low"


def test_bulk_toggle_every_item_in_a_list_across_pages(owner_client, shop):
    for v in shop.values():
        v.set_stock_level("low")
    owner_client.post(reverse("owner:stock_bulk"), {"all_pages": "1", "tab": "low", "level": "normal"})
    assert all(level(v) == "normal" for v in shop.values())


def test_bulk_with_nothing_selected_changes_nothing(owner_client, shop):
    shop["ream"].set_stock_level("low")
    r = owner_client.post(reverse("owner:stock_bulk"), {"level": "out"}, follow=True)
    assert level(shop["ream"]) == "low" and "Nothing was selected" in r.content.decode()


def test_bulk_ignores_other_stores_items(owner_client, shop):
    other = Business.objects.create(name="Other", slug="other-shop")
    cat = Category.objects.create(business=other, name="X", slug="x")
    theirs = Variant.objects.create(product=Product.objects.create(business=other, name="THEIRS", slug="theirs", category=cat), pack_unit="1")
    mine = shop["ream"]
    owner_client.post(reverse("owner:stock_bulk"), {"ids": [theirs.pk, mine.pk], "level": "out"})
    assert level(theirs) == "normal" and level(mine) == "out"


def test_search_and_filter_on_the_stock_tabs(owner_client, shop):
    shop["ream"].set_stock_level("low")
    shop["pen"].set_stock_level("low")
    html = page(owner_client, "owner:stocks", q="ballpen")
    assert "12 PCS" in html and "1 REAM" not in html


def test_dashboard_counts_low_and_out(owner_client, shop):
    shop["ream"].set_stock_level("low")
    html = page(owner_client, "owner:dashboard")
    assert "Low Quantity" in html and "Out of Stock" in html


def test_products_page_shows_and_filters_low_quantity(owner_client, shop):
    shop["pen"].set_stock_level("low")
    assert "Low Quantity" in page(owner_client, "owner:products")
    html = page(owner_client, "owner:products", stock="low")
    assert "BALLPEN" in html and "BOND PAPER" not in html


def test_stocks_pages_need_an_owner(client, shop):
    for name in ("owner:stocks", "owner:out_of_stock"):
        assert client.get(reverse(name)).status_code == 302
    assert client.get(reverse("owner:to_buy", args=["low"])).status_code == 302
    assert client.post(reverse("owner:stock_bulk"), {"level": "out"}).status_code == 302


# ------------------------------------------------------------ To Buy lists


def test_to_buy_lists_hold_the_right_items(owner_client, shop):
    shop["ream"].set_stock_level("low")
    shop["box"].set_stock_level("out")
    low = page(owner_client, "owner:to_buy", "low")
    assert "To Buy: Low Quantity Stocks" in low and "BOND PAPER" in low and "WHITE" in low
    assert "YELLOW" not in low and "BALLPEN" not in low
    out = page(owner_client, "owner:to_buy", "out")
    assert "To Buy: Out of Stock" in out and "YELLOW" in out and "WHITE" not in out
    both = page(owner_client, "owner:to_buy", "both")
    assert "YELLOW" in both and "WHITE" in both and "BALLPEN" not in both
    assert owner_client.get(reverse("owner:to_buy", args=["nope"])).status_code == 404


def test_to_buy_leaves_out_buy_as_options_like_1_doz_or_12_pcs(owner_client, shop):
    shop["ream"].contents = "500 SHEETS"
    shop["ream"].save()
    shop["ream"].set_stock_level("out")
    html = page(owner_client, "owner:to_buy", "out")
    assert "WHITE" in html and "1 REAM" not in html and "500 SHEETS" not in html


def test_two_buy_as_options_of_one_variant_are_one_line(owner_client, shop):
    box = Variant.objects.create(product=shop["ream"].product, variant_name="WHITE", pack_unit="1 CASE")
    shop["ream"].set_stock_level("out")
    box.set_stock_level("out")
    html = page(owner_client, "owner:to_buy", "out")
    assert html.count('data-size="WHITE"') == 1
    assert 'class="tb-n">1<' in html


def test_items_toggled_away_leave_the_to_buy_lists(owner_client, shop):
    ream = shop["ream"]
    ream.set_stock_level("low")
    assert "WHITE" in page(owner_client, "owner:to_buy", "low")
    ream.set_stock_level("out")  # moved to Out of Stock
    assert "WHITE" not in page(owner_client, "owner:to_buy", "low")
    assert "WHITE" in page(owner_client, "owner:to_buy", "out")
    ream.set_stock_level("normal")  # back in stock: on neither list
    assert "WHITE" not in page(owner_client, "owner:to_buy", "out")
    assert "WHITE" not in page(owner_client, "owner:to_buy", "both")


def test_to_buy_preview_is_editable_and_offers_paper_sizes(owner_client, shop):
    shop["ream"].set_stock_level("low")
    html = page(owner_client, "owner:to_buy", "low")
    assert 'class="tb-amt"' in html and 'class="tb-unit"' in html  # type any amount and any unit
    assert 'list="tb-units"' in html
    for paper in ("Letter", "Legal", "A4", "A5", "A3", "Long Bond", "Half Letter"):
        assert paper in html
    assert "Save as Image" in html and "Print" in html


def test_stocks_page_links_to_the_three_to_buy_lists(owner_client, shop):
    html = page(owner_client, "owner:stocks")
    for kind in ("low", "out", "both"):
        assert reverse("owner:to_buy", args=[kind]) in html


def test_search_suggests_existing_products(owner_client, shop):
    shop["ream"].set_stock_level("out")
    data = owner_client.get(reverse("owner:to_buy_search") + "?q=bond+ream").json()
    assert [r["id"] for r in data["results"]] == [f"{shop['ream'].product_id}:WHITE"]
    assert data["results"][0]["level"] == "out" and data["results"][0]["name"] == "BOND PAPER"
    assert owner_client.get(reverse("owner:to_buy_search") + "?q=").json()["results"] == []
    assert owner_client.get(reverse("owner:to_buy_search") + "?q=bond").json()["exact"] is False
    assert owner_client.get(reverse("owner:to_buy_search") + "?q=bond paper").json()["exact"] is True


def test_a_new_name_becomes_an_out_of_stock_product(owner_client, shop):
    r = owner_client.post(reverse("owner:to_buy_new"), {"name": "  Glitter   Glue "}, **JSON)
    data = r.json()
    assert data["ok"] and data["created"] and data["row"]["level"] == "out"
    product = Product.objects.get(name="Glitter Glue")
    v = product.variants.get()
    assert v.is_out_of_stock and v.needs_review and product.is_active
    assert product.category.name == "New Products" and product.category.business_id == product.business_id
    assert "Glitter Glue" in page(owner_client, "owner:stocks", tab="out")  # on the Out of Stock list now
    assert "Glitter Glue" in page(owner_client, "owner:to_buy", "out")


def test_a_name_that_already_exists_is_never_created_twice(owner_client, shop):
    before = Product.objects.count()
    r = owner_client.post(reverse("owner:to_buy_new"), {"name": "bond paper"}, **JSON).json()
    assert r["ok"] is False and r["exists"] is True and len(r["results"]) == 2  # WHITE and YELLOW
    assert Product.objects.count() == before
    # a name that only exists in the Removed list is not duplicated either
    Product.objects.get(name="BALLPEN").soft_remove()
    r = owner_client.post(reverse("owner:to_buy_new"), {"name": "Ballpen"}, **JSON).json()
    assert r["ok"] is False and r.get("removed") and Product.objects.count() == before


def test_a_second_new_product_reuses_the_new_products_category(owner_client, shop):
    for name in ("Gel Pen", "Highlighter"):
        assert owner_client.post(reverse("owner:to_buy_new"), {"name": name}, **JSON).json()["ok"]
    assert Category.objects.filter(name="New Products").count() == 1


def test_new_product_needs_a_name(owner_client, shop):
    assert owner_client.post(reverse("owner:to_buy_new"), {"name": "   "}, **JSON).status_code == 400


def test_low_quantity_items_can_still_be_bought_in_the_shop(client, shop):
    from helpers import sf

    shop["ream"].set_stock_level("low")
    assert not Variant.objects.get(pk=shop["ream"].pk).is_out_of_stock
    r = client.post(sf("cart_add"), {"variant": shop["ream"].pk, "mode": "pack", "qty": 1})
    assert r.status_code in (200, 302)


# ------------------------------------------------------------ Checklist tab


def make_list(client, items=None, kind="both"):
    items = [
        {"section": "Out of Stock", "name": "BOND PAPER", "size": "WHITE", "amount": "5 reams"},
        {"section": "Low Quantity", "name": "BALLPEN", "size": "", "amount": ""},
    ] if items is None else items
    return client.post(reverse("owner:checklist_create"), data=__import__("json").dumps({"kind": kind, "items": items}),
                       content_type="application/json")


def test_generate_checklist_saves_the_list_and_shows_it_in_the_checklist_tab(owner_client, shop):
    r = make_list(owner_client)
    assert r.status_code == 200 and r.json()["ok"] and r.json()["count"] == 2
    lst = ToBuyList.objects.get()
    assert r.json()["name"] == lst.name and ", " in lst.name  # named by the date and time it was made
    assert lst.items.count() == 2 and lst.items.first().amount == "5 reams"
    html = page(owner_client, "owner:stocks", tab="checklist")
    assert lst.name in html and "BOND PAPER" in html and "5 reams" in html
    assert "Mark as Done" in html and "Delete" in html and 'id="cl-all"' in html and "Select All" in html
    assert "<details" in html  # each list collapses


def test_tabs_are_above_select_all_and_include_checklist(owner_client, shop):
    shop["ream"].set_stock_level("low")
    html = page(owner_client, "owner:stocks")
    assert html.index("Low Quantity Stocks") < html.index("Select All")
    assert html.index(">Checklist") < html.index("Select All")
    assert "Out of Stock" in html


def test_tick_items_mark_done_and_delete_checklists(owner_client, shop):
    make_list(owner_client)
    make_list(owner_client)
    first, second = ToBuyList.objects.order_by("pk")
    item = first.items.first()
    r = owner_client.post(reverse("owner:checklist_item", args=[item.pk]), {"checked": "1"})
    assert r.json() == {"ok": True, "checked": 1, "total": 2}
    item.refresh_from_db()
    assert item.is_checked
    owner_client.post(reverse("owner:checklist_bulk"), {"action": "done", "ids": [first.pk, second.pk]})
    assert ToBuyList.objects.filter(is_done=True).count() == 2
    owner_client.post(reverse("owner:checklist_bulk"), {"action": "undone", "ids": [first.pk]})
    assert not ToBuyList.objects.get(pk=first.pk).is_done
    owner_client.post(reverse("owner:checklist_bulk"), {"action": "delete", "ids": [first.pk, second.pk]})
    assert ToBuyList.objects.count() == 0
    # marking done or deleting never touches stock
    assert level(shop["ream"]) == "normal"


def test_checklists_are_private_to_their_store_and_need_items(owner_client, shop):
    other = Business.objects.create(name="Other", slug="other-two")
    theirs = ToBuyList.objects.create(business=other)
    item = ToBuyItem.objects.create(to_buy_list=theirs, name="X")
    assert owner_client.post(reverse("owner:checklist_item", args=[item.pk]), {"checked": "1"}).status_code == 404
    owner_client.post(reverse("owner:checklist_bulk"), {"action": "delete", "ids": [theirs.pk]})
    assert ToBuyList.objects.filter(pk=theirs.pk).exists()
    assert make_list(owner_client, items=[]).status_code == 400
    assert owner_client.post(reverse("owner:checklist_create"), data="nonsense", content_type="application/json").status_code == 400


def test_to_buy_page_has_generate_checklist_button(owner_client, shop):
    assert "Generate Checklist" in page(owner_client, "owner:to_buy", "both")


def test_product_editor_shows_stock_first(owner_client, shop):
    html = page(owner_client, "owner:product_panel", shop["ream"].product_id)
    assert html.index("pp-sec-stock") < html.index("Product Details")
    assert html.index("Stock</h3>") < html.index("Product Details")


def test_done_checklist_ticks_everything_and_undone_keeps_only_manual_ticks(owner_client, shop):
    make_list(owner_client)
    lst = ToBuyList.objects.get()
    first, second = list(lst.items.all())[:2]
    owner_client.post(reverse("owner:checklist_item", args=[first.pk]), {"checked": "1"})
    owner_client.post(reverse("owner:checklist_bulk"), {"action": "done", "ids": [lst.pk]})
    url = reverse("owner:stocks") + "?tab=checklist"
    html = owner_client.get(url).content.decode()
    assert html.count(" checked disabled>") == lst.items.count()
    blocked = owner_client.post(reverse("owner:checklist_item", args=[second.pk]), {"checked": "0"})
    assert blocked.status_code == 409
    owner_client.post(reverse("owner:checklist_bulk"), {"action": "undone", "ids": [lst.pk]})
    assert [i.is_checked for i in lst.items.all()].count(True) == 1
    assert " checked disabled>" not in owner_client.get(url).content.decode()


def test_removed_page_bulk_restore_and_delete(owner_client, shop):
    product = Product.objects.filter(is_active=True).first()
    product.is_active = False
    product.save()
    url = reverse("owner:removed_bulk")
    assert 'id="rm-all"' in owner_client.get(reverse("owner:removed")).content.decode()
    owner_client.post(url, {"action": "restore", "p": [product.pk]})
    product.refresh_from_db()
    assert product.is_active
    product.is_active = False
    product.save()
    ask = owner_client.post(url, {"action": "delete", "p": [product.pk]})
    assert "cannot be undone" in ask.content.decode() and Product.objects.filter(pk=product.pk).exists()
    owner_client.post(url, {"one": f"delete:p:{product.pk}", "confirmed": "yes"})
    assert not Product.objects.filter(pk=product.pk).exists()
