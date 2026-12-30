"""Province / city / barangay dropdowns: the offline lists, the local endpoints, the server checks."""


from decimal import Decimal

import pytest
from django.urls import reverse
from helpers import PW, make_shopper, sf, signup_data

from catalog import psgc
from catalog.models import Business, Category, Customer, Product, Variant
from orders import services
from orders.models import Order, OrderSettings


@pytest.fixture(autouse=True)
def _clear_cache():
    from django.core.cache import cache

    cache.clear()  # the checkout rate limit lives in the cache


@pytest.fixture
def store(db):
    return Business.default()


@pytest.fixture
def item(db):
    cat = Category.objects.create(name="PAPER", slug="paper")
    p = Product.objects.create(name="BOND PAPER", slug="bond-paper", category=cat)
    return Variant.objects.create(product=p, pack_unit="1 REAM", pack_price=Decimal("100.00"),
                                  piece_price=Decimal("2.00"))


# ------------------------------------------------------------------ the lists


def test_every_province_is_listed():
    names = psgc.provinces()
    assert len(names) >= 82  # the 82 provinces, plus Metro Manila and the BARMM special area
    for expected in ("Abra", "Cavite", "Cebu", "Batanes", "Sulu", "Maguindanao del Sur",
                     "Davao Occidental", "Metro Manila"):
        assert expected in names
    assert names == sorted(names, key=str.casefold)


def test_cities_and_barangays_only_for_their_parent():
    cavite = psgc.cities("Cavite")
    assert "City of Dasmariñas" in cavite and "City of Imus" in cavite
    assert "City of Cebu" not in cavite and "City of Makati" not in cavite
    assert len(cavite) == 23
    dasma = psgc.barangays("Cavite", "City of Dasmariñas")
    assert "Burol" in dasma and len(dasma) == 75
    assert psgc.barangays("Cebu", "City of Dasmariñas") == []  # city is not in that province
    assert psgc.barangays("", "City of Dasmariñas") == []


def test_cities_filed_as_their_own_province_sit_in_the_real_province():
    assert "City of Cebu" in psgc.cities("Cebu")
    assert "City of Davao" in psgc.cities("Davao del Sur")
    assert "City of Baguio" in psgc.cities("Benguet")
    assert "City of Isabela" in psgc.cities("Basilan")
    assert "Cebu City" not in psgc.provinces() and "City of Cebu" not in psgc.provinces()


def test_metro_manila_has_no_province_so_it_is_one_list_of_cities():
    cities = psgc.cities("Metro Manila")
    assert {"City of Manila", "Quezon City", "City of Makati", "Pateros", "Pasay City"} <= set(cities)
    assert "Binondo" not in cities and "Tondo I/II" not in cities  # districts are folded into Manila
    assert len(psgc.barangays("Metro Manila", "City of Manila")) == 897
    assert psgc.find_province("NCR") == "Metro Manila"


def test_resolve_accepts_common_spellings_and_returns_official_names():
    picked, errors = psgc.resolve("cavite", "Dasmarinas City", "burol")
    assert errors == {}
    assert picked == {"province": "Cavite", "city": "City of Dasmariñas", "barangay": "Burol"}


def test_resolve_rejects_a_barangay_from_another_city_or_a_city_from_another_province():
    other = psgc.barangays("Cavite", "City of Imus")[0]
    assert "barangay" in psgc.resolve("Cavite", "City of Dasmariñas", other)[1]
    assert "city" in psgc.resolve("Cebu", "City of Imus", "")[1]
    assert "province" in psgc.resolve("Atlantis", "", "")[1]
    assert "city" in psgc.resolve("", "City of Imus", "")[1]  # no province picked first


# ------------------------------------------------------------------ the local endpoints


def test_endpoints_serve_the_same_lists_without_login(client):
    data = client.get(reverse("psgc_provinces")).json()
    assert "Cavite" in data["provinces"]
    cities = client.get(reverse("psgc_cities"), {"province": "Cavite"}).json()["cities"]
    assert cities == psgc.cities("Cavite")
    brgys = client.get(reverse("psgc_barangays"),
                       {"province": "Cavite", "city": "City of Imus"}).json()["barangays"]
    assert "Alapan I-A" in brgys
    assert client.get(reverse("psgc_cities"), {"province": "Nope"}).json() == {"cities": []}
    assert client.get(reverse("psgc_barangays"), {"province": "Cebu", "city": "City of Imus"}).json() \
        == {"barangays": []}
    assert client.post(reverse("psgc_cities")).status_code == 405
    assert "max-age" in client.get(reverse("psgc_cities"), {"province": "Cavite"})["Cache-Control"]


# ------------------------------------------------------------------ sign-up, set-up, My Account


def signup(client, **extra):
    return client.post(sf("customer_signup"), signup_data(**extra))


def test_signup_page_has_linked_dropdowns_and_locks_children_until_parent_is_picked(client, store):
    page = client.get(sf("customer_signup")).content.decode()
    for level in ("province", "city", "barangay"):
        assert f'data-psgc="{level}"' in page
    assert page.count("<option") > 80  # all the provinces are in the page
    # City and barangay are locked and empty until a parent is chosen.
    form = client.get(sf("customer_signup")).context["form"]
    assert form.fields["city"].widget.attrs["disabled"] == "disabled"
    assert form.fields["barangay"].widget.attrs["disabled"] == "disabled"
    assert [c[0] for c in form.fields["city"].widget.choices] == [""]
    assert "address-picker.js" in page
    assert "sf-auth-card-wide" in page  # the wide, rows-and-columns card


def test_signup_stores_official_names(client, store):
    assert signup(client, city="Dasmarinas City", barangay="Burol").status_code == 302
    c = Customer.objects.get()
    assert (c.province, c.city, c.barangay) == ("Cavite", "City of Dasmariñas", "Burol")


def test_signup_rejects_a_barangay_that_is_not_in_the_city(client, store):
    other = psgc.barangays("Cavite", "City of Imus")[0]
    r = signup(client, barangay=other)
    assert r.status_code == 200 and Customer.objects.count() == 0
    assert "not in City of Dasmariñas" in r.content.decode()


def test_signup_rejects_a_city_that_is_not_in_the_province(client, store):
    r = signup(client, province="Cebu")
    assert r.status_code == 200 and Customer.objects.count() == 0
    assert "not in Cebu" in r.content.decode()


@pytest.mark.parametrize("missing", ["province", "city", "barangay"])
def test_signup_needs_each_dropdown(client, store, missing):
    assert signup(client, **{missing: ""}).status_code == 200
    assert Customer.objects.count() == 0


def test_a_bad_post_keeps_the_picks_so_the_lists_are_still_filled(client, store):
    r = signup(client, username="a b")  # wrong username only
    form = r.context["form"]
    assert form.fields["city"].widget.choices[1][0] in psgc.cities("Cavite")
    assert "disabled" not in form.fields["city"].widget.attrs
    assert "disabled" not in form.fields["barangay"].widget.attrs
    assert any(b[0] == "Burol" for b in form.fields["barangay"].widget.choices)


def test_metro_manila_address_works(client, store):
    r = signup(client, province="Metro Manila", city="Quezon City",
               barangay=psgc.barangays("Metro Manila", "Quezon City")[0])
    assert r.status_code == 302
    assert Customer.objects.get().province == "Metro Manila"


def test_no_hand_typed_notice_is_ever_shown(client, store):
    assert "typed in by hand" not in client.get(sf("customer_signup")).content.decode()


def test_profile_links_box_takes_pasted_links_of_any_site(client, store):
    make_shopper(store, "l@example.com", username="linky")
    client.post(sf("customer_login"), {"username": "linky", "password": PW})
    base = signup_data("l@example.com", username="linky")
    page = client.get(sf("customer_account")).content.decode()
    assert "Social Media Links" in page and "https://www.facebook.com/your.name" in page
    for typed, kept in (("https://www.facebook.com/mia.cruz?ref=x", ["https://www.facebook.com/mia.cruz"]),
                        ("facebook.com/profile.php?id=100012345678901", ["https://www.facebook.com/profile.php?id=100012345678901"]),
                        ("instagram.com/mia.cruz\nhttps://x.com/mia", ["https://www.instagram.com/mia.cruz", "https://x.com/mia"])):
        assert client.post(sf("customer_account"), {**base, "social_urls": typed}).status_code == 302
        assert Customer.objects.get(username="linky").social_urls == kept
    shown = client.get(sf("customer_account")).content.decode()
    assert "https://www.instagram.com/mia.cruz" in shown and "https://x.com/mia" in shown
    assert client.post(sf("customer_account"), {**base, "social_urls": "not a link!!"}).status_code == 200
    assert client.post(sf("customer_account"), {**base, "social_urls": "@mia.cruz"}).status_code == 200


def test_old_free_text_shopper_keeps_working_and_is_asked_to_pick_again(client, store):
    old = make_shopper(store, "old@example.com", username="oldie", barangay="Some Purok",
                       city="Dasmarinas City", province="Cavite")
    old.barangay, old.city = "Some Purok", "Dasmarinas City"
    old.save()
    assert old.profile_complete  # not locked out
    assert client.post(sf("customer_login"), {"username": "oldie", "password": PW}).status_code == 302
    page = client.get(sf("customer_account"))
    form = page.context["form"]
    # What matches the lists is picked for them; the hand-typed barangay is not.
    assert (form.initial["province"], form.initial["city"], form.initial["barangay"]) == (
        "Cavite", "City of Dasmariñas", "")
    assert form.address_needs_repick
    assert "typed in by hand" not in page.content.decode()  # no notice; just pre-picked
    data = signup_data("old@example.com", username="oldie", barangay="")
    assert client.post(sf("customer_account"), data).status_code == 200  # must pick a barangay
    data["barangay"] = "Burol"
    assert client.post(sf("customer_account"), data).status_code == 302
    old.refresh_from_db()
    assert (old.city, old.barangay) == ("City of Dasmariñas", "Burol")
    assert not client.get(sf("customer_account")).context["form"].address_needs_repick


def test_setup_popup_is_wide_has_rows_and_validates_the_address(client, store):
    make_shopper(store, "new@example.com", username="newbie", phone="")  # profile not complete yet
    r = client.post(sf("customer_login"), {"username": "newbie", "password": PW})
    assert r.status_code == 302 and r["Location"].startswith(sf("customer_complete"))
    page = client.get(sf("customer_complete")).content.decode()
    assert "modal-xl" in page and 'data-psgc="province"' in page and 'class="row"' in page
    bad = client.post(sf("customer_complete"), signup_data("new@example.com", username="newbie",
                                                            province="Cebu"))
    assert bad.status_code == 200 and "not in Cebu" in bad.content.decode()
    ok = client.post(sf("customer_complete"), signup_data("new@example.com", username="newbie"))
    assert ok.status_code == 302


# ------------------------------------------------------------------ checkout and delivery rules


FORM = {"name": "Ana Cruz", "phone": "0917 123 4567", "fulfilment": "delivery", "street": "1 A St"}


def place(client, item, **over):
    client.post(sf("cart_add"), {"variant": item.pk, "mode": "pack", "qty": 1})
    return client.post(sf("checkout"), {**FORM, **over})


def test_checkout_delivery_needs_a_matching_province_city_and_barangay(client, store, item):
    ok = dict(province="Cavite", city="City of Dasmariñas", barangay="Burol")
    assert place(client, item, **{**ok, "barangay": ""}).status_code == 200
    assert place(client, item, **{**ok, "province": "Cebu"}).status_code == 200
    other = psgc.barangays("Cavite", "City of Imus")[0]
    assert place(client, item, **{**ok, "barangay": other}).status_code == 200
    assert Order.objects.count() == 0
    assert place(client, item, **ok).status_code == 302
    o = Order.objects.get()
    assert (o.province, o.city, o.barangay) == ("Cavite", "City of Dasmariñas", "Burol")


def test_pickup_does_not_need_an_address(client, store, item):
    assert place(client, item, fulfilment="pickup").status_code == 302


def test_delivery_rules_use_the_picked_city_and_not_just_a_typed_one(client, store, item):
    s = OrderSettings.for_business(store)
    assert s.local_areas == "Dasmariñas City, Cavite"
    inside = place(client, item, province="Cavite", city="City of Dasmariñas", barangay="Burol")
    assert inside.status_code == 302
    assert Order.objects.get().is_local
    Order.objects.all().delete()
    outside = place(client, item, province="Cavite", city="City of Imus", barangay="Alapan I-A")
    assert outside.status_code == 302
    assert not Order.objects.get().is_local
    # The official spelling the dropdown sends is what the delivery area matching understands.
    assert services.is_local(s, "City of Dasmariñas") and not services.is_local(s, "City of Imus")
    assert services.assess(s, "delivery", "City of Dasmariñas", "Cavite")["zone"] == "home"
    assert services.assess(s, "delivery", "City of Imus", "Cavite")["zone"] == "outside"


def test_blocked_area_still_blocks_with_dropdown_names(client, store, item):
    s = OrderSettings.for_business(store)
    s.allow_outside = False
    s.save()
    r = place(client, item, province="Metro Manila", city="City of Manila", barangay="Barangay 1")
    assert r.status_code == 200 and Order.objects.count() == 0
    assert "can't deliver to that address" in r.content.decode()


def test_checkout_page_is_prefilled_from_a_picked_account_address(client, store, item):
    make_shopper(store, "mia@example.com", username="mia", barangay="Burol",
                 city="City of Dasmariñas", province="Cavite")
    client.post(sf("customer_login"), {"username": "mia", "password": PW})
    client.post(sf("cart_add"), {"variant": item.pk, "mode": "pack", "qty": 1})
    form = client.get(sf("checkout")).context["form"]
    assert (form.initial["province"], form.initial["city"], form.initial["barangay"]) == (
        "Cavite", "City of Dasmariñas", "Burol")
    assert not form.address_needs_repick


# ------------------------------------------------------------------ first name and last name


def test_signup_needs_first_and_last_name_and_stores_the_full_name(client, store):
    for missing in ("first_name", "last_name"):
        assert signup(client, **{missing: ""}).status_code == 200
    assert Customer.objects.count() == 0
    assert signup(client, first_name="  Maria  Clara ", last_name="Dela Cruz").status_code == 302
    assert Customer.objects.get().full_name == "Maria Clara Dela Cruz"


def test_old_single_name_is_split_with_the_last_word_as_last_name(client, store):
    from catalog.customer_forms import split_name

    assert split_name("Maria Clara Cruz") == ("Maria Clara", "Cruz")
    assert split_name("Olga") == ("Olga", "")
    make_shopper(store, "n@example.com", username="nina", full_name="Nina Santos")
    client.post(sf("customer_login"), {"username": "nina", "password": PW})
    page = client.get(sf("customer_account"))
    assert page.context["form"].initial["first_name"] == "Nina"
    assert page.context["form"].initial["last_name"] == "Santos"
    body = page.content.decode()
    assert 'name="first_name"' in body and 'name="last_name"' in body and "Nina Santos" in body
    # A shopper whose old name was one word must add a last name when they next save.
    data = signup_data("n@example.com", username="nina", last_name="")
    assert client.post(sf("customer_account"), data).status_code == 200
    data["last_name"] = "Reyes"
    assert client.post(sf("customer_account"), data).status_code == 302
    assert Customer.objects.get(username="nina").full_name == "Mia Reyes"


def test_social_links_are_marked_optional_everywhere(client, store, item):
    make_shopper(store, "o@example.com", username="opt")
    client.post(sf("customer_login"), {"username": "opt", "password": PW})
    assert "(Optional. So the store can contact you about your orders.)" in client.get(sf("customer_account")).content.decode()
    client.post(sf("cart_add"), {"variant": item.pk, "mode": "pack", "qty": 1})
    checkout = client.get(sf("checkout")).content.decode()
    assert "Social Media Links" in checkout and "(Optional. So the store can contact you about your order.)" in checkout
    home = client.get(sf("home"), follow=True)
    assert home.status_code == 200


def test_free_delivery_places_match_city_and_province(store):
    s = OrderSettings.for_business(store)
    s.local_areas = "City of Dasmariñas, Cavite\nCity of Imus, Cavite\nCity of Manila, Metro Manila"
    s.save()
    assert services.is_local(s, "City of Imus", "Cavite")
    assert services.is_local(s, "Dasmariñas City")  # no province given: the city alone matches
    assert not services.is_local(s, "Cavite City", "Cavite")  # a province name is not a town
    assert not services.is_local(s, "City of Imus", "Laguna")
    assert services.assess(s, "delivery", "City of Manila", "Metro Manila")["zone"] == "home"
    assert len(services.delivery_config(s)["local_pairs"]) == 3
