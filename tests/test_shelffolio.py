"""ShelfFolio: business accounts, tenant isolation, templates and publishing."""

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from catalog.models import Business, Category, Product, Variant

pytestmark = pytest.mark.django_db

SIGNUP = {
    "business_name": "Mang Tomas Eatery",
    "email": "Tomas@Example.com",
    "contact_number": "0917 123 4567",
    "password": "a-long-Passphrase-77",
    "confirm_password": "a-long-Passphrase-77",
    "business_type": "food_beverage",
    "business_type_other": "",
}


def signup(client, **changes):
    return client.post(reverse("accounts:signup"), {**SIGNUP, **changes})


def make_business(name="Shop A", email="a@example.com"):
    user = get_user_model().objects.create_user(username=email, email=email, password="x" * 14)
    from django.contrib.auth.models import Group

    group, _ = Group.objects.get_or_create(name="Owner")
    user.groups.add(group)
    from catalog.models import unique_business_slug

    return Business.objects.create(owner=user, name=name, slug=unique_business_slug(name))


def add_item(business, name="WIDGET", price="10.00", category="STUFF"):
    cat, _ = Category.objects.get_or_create(
        business=business, name=category, defaults={"slug": category.lower()}
    )
    product = Product.objects.create(
        business=business,
        category=cat,
        name=name,
        slug=f"{business.slug}-{name.lower().replace(' ', '-')}",
    )
    Variant.objects.create(product=product, pack_unit="1 PC", pack_price=Decimal(price))
    return product


def login(client, business):
    client.force_login(business.owner)


# ---------------------------------------------------------------- sign-up


def test_signup_page_has_all_fields(client):
    html = client.get(reverse("accounts:signup")).content.decode()
    for label in (
        "Business Name", "Email", "Contact Number", "Password", "Confirm Password",
        "Business Type", "Services", "E-commerce", "Food &amp; Beverage", "Others",
    ):  # fmt: skip
        assert label in html


def test_signup_creates_account_business_and_logs_in(client):
    response = signup(client)
    assert response.status_code == 302 and response.url == reverse("owner:dashboard")
    business = Business.objects.get(name="Mang Tomas Eatery")
    assert business.slug == "mang-tomas-eatery"
    assert business.email == "tomas@example.com" and business.contact_number == "0917 123 4567"
    assert business.business_type == "food_beverage"
    assert business.is_published is False and business.template == "classic"
    assert business.owner.check_password("a-long-Passphrase-77")
    assert business.owner.groups.filter(name="Owner").exists()
    assert client.get(reverse("owner:dashboard")).status_code == 200  # logged in


def test_signup_others_requires_a_description(client):
    assert "tell us what kind" in signup(client, business_type="others").content.decode()
    assert not Business.objects.filter(name="Mang Tomas Eatery").exists()
    signup(client, business_type="others", business_type_other="Pet grooming")
    business = Business.objects.get(name="Mang Tomas Eatery")
    assert business.type_label == "Pet grooming"


def test_signup_drops_other_text_for_listed_types(client):
    signup(client, business_type_other="ignored")
    assert Business.objects.get(name="Mang Tomas Eatery").business_type_other == ""


def test_signup_password_must_match_and_be_strong(client):
    assert "do not match" in signup(client, confirm_password="different").content.decode()
    assert signup(client, password="12345678", confirm_password="12345678").status_code == 200
    assert not get_user_model().objects.filter(username="tomas@example.com").exists()


def test_signup_rejects_duplicate_email_and_bad_phone(client):
    signup(client)
    client.logout()
    assert "already exists" in signup(client, business_name="Other").content.decode()
    assert (
        "valid contact number"
        in signup(client, email="new@example.com", contact_number="abc").content.decode()
    )


def test_business_names_are_unique_because_owners_log_in_with_them(client):
    make_business("Same Name", "one@example.com")
    html = signup(client, business_name="same  NAME", email="two@example.com").content.decode()
    assert "already taken" in html
    assert Business.objects.filter(name__iexact="same name").count() == 1


def test_business_cannot_take_a_reserved_link(client):
    signup(client, business_name="Signup")
    assert Business.objects.get(name="Signup").slug != "signup"


def test_new_owner_can_log_in_with_email(client):
    signup(client)
    client.logout()
    response = client.post(
        reverse("owner:login"), {"username": "tomas@example.com", "password": SIGNUP["password"]}
    )
    assert response.status_code == 302


def test_landing_page_and_login_link(client):
    html = client.get(reverse("accounts:landing")).content.decode()
    assert "Create Your Business Account" in html


# ---------------------------------------------------------------- tenant isolation


def test_owner_sees_only_their_own_products(client):
    a, b = make_business("Shop A", "a@example.com"), make_business("Shop B", "b@example.com")
    add_item(a, "ALPHA ITEM")
    add_item(b, "BRAVO ITEM")
    login(client, a)
    html = client.get(reverse("owner:products")).content.decode()
    assert "ALPHA ITEM" in html and "BRAVO ITEM" not in html


def test_owner_cannot_open_or_change_another_business_product(client):
    a, b = make_business("Shop A", "a@example.com"), make_business("Shop B", "b@example.com")
    other = add_item(b, "BRAVO ITEM")
    login(client, a)
    assert client.get(reverse("owner:product_edit", args=[other.pk])).status_code == 404
    assert client.post(reverse("owner:product_remove", args=[other.pk])).status_code == 404
    variant = other.variants.get()
    assert (
        client.post(
            reverse("owner:save_price", args=[variant.pk]), {"pack_price": "1.00"}
        ).status_code
        == 404
    )
    variant.refresh_from_db()
    assert variant.pack_price == Decimal("10.00") and Product.objects.get(pk=other.pk).is_active


def test_csv_backup_only_contains_own_products(client):
    a, b = make_business("Shop A", "a@example.com"), make_business("Shop B", "b@example.com")
    add_item(a, "ALPHA ITEM")
    add_item(b, "BRAVO ITEM")
    login(client, a)
    text = client.get(reverse("owner:export_csv")).content.decode()
    assert "ALPHA ITEM" in text and "BRAVO ITEM" not in text


def test_new_business_adds_product_with_new_category_and_sizes(client):
    signup(client)
    response = client.post(
        reverse("owner:product_add"), {"name": "Sisig", "category": "", "new_category": "Mains"}
    )
    product = Product.objects.get(name="Sisig")
    assert response.status_code == 302
    business = Business.objects.get(name="Mang Tomas Eatery")
    assert product.business == business and product.category.business == business
    assert product.category.name == "Mains"


def test_product_needs_a_category(client):
    signup(client)
    html = client.post(reverse("owner:product_add"), {"name": "Sisig"}).content.decode()
    assert "Choose a category" in html and not Product.objects.exists()


def test_category_names_can_repeat_across_businesses():
    a, b = make_business("Shop A", "a@example.com"), make_business("Shop B", "b@example.com")
    add_item(a, "X", category="DRINKS")
    add_item(b, "Y", category="DRINKS")
    assert Category.objects.filter(name="DRINKS").count() == 2


def test_cannot_pick_another_business_category_for_a_product(client):
    a, b = make_business("Shop A", "a@example.com"), make_business("Shop B", "b@example.com")
    foreign = add_item(b, "BRAVO").category
    login(client, a)
    response = client.post(reverse("owner:product_add"), {"name": "Sneaky", "category": foreign.pk})
    assert response.status_code == 200 and not Product.objects.filter(name="Sneaky").exists()


# ---------------------------------------------------------------- publish


def test_unpublished_storefront_is_hidden_but_owner_can_preview(client):
    shop = make_business("Shop A", "a@example.com")
    add_item(shop, "ALPHA ITEM")
    url = reverse("storefront:home", args=[shop.slug])
    assert client.get(url).status_code == 404
    login(client, shop)
    html = client.get(url).content.decode()
    assert "Preview only" in html


def test_other_owner_cannot_preview_unpublished_storefront(client):
    a, b = make_business("Shop A", "a@example.com"), make_business("Shop B", "b@example.com")
    login(client, b)
    assert client.get(reverse("storefront:home", args=[a.slug])).status_code == 404


def test_publish_needs_a_product_with_a_size(client):
    signup(client)
    client.post(reverse("owner:publish"), {"action": "publish"})
    assert not Business.objects.get(name="Mang Tomas Eatery").is_published


def test_publish_flow_gives_a_shelffolio_link_and_goes_live(client):
    signup(client)
    business = Business.objects.get(name="Mang Tomas Eatery")
    add_item(business, "SISIG", price="150.00")
    page = client.get(reverse("owner:publish")).content.decode()
    link = f"/shelffolio/{business.slug}/"
    assert "shelffolio" in link and f"http://testserver{link}" in page
    client.post(reverse("owner:publish"), {"action": "publish"})
    business.refresh_from_db()
    assert business.is_published and business.published_at
    client.logout()
    public = client.get(link)
    assert public.status_code == 200 and "Mang Tomas Eatery" in public.content.decode()
    assert "SISIG" in client.get(link + "shop/").content.decode()
    assert client.get(link + "product/" + business.products.get().slug + "/").status_code == 200


def test_unpublish_hides_the_storefront_again(client):
    signup(client)
    business = Business.objects.get(name="Mang Tomas Eatery")
    add_item(business)
    client.post(reverse("owner:publish"), {"action": "publish"})
    client.post(reverse("owner:publish"), {"action": "unpublish"})
    client.logout()
    assert client.get(f"/shelffolio/{business.slug}/").status_code == 404


def test_publish_requires_post_and_login(client):
    assert client.get(reverse("owner:publish")).status_code == 302
    shop = make_business()
    add_item(shop)
    login(client, shop)
    client.get(reverse("owner:publish"))
    shop.refresh_from_db()
    assert shop.is_published is False  # a GET never publishes


def test_choose_template_and_it_shows_on_the_storefront(client):
    shop = make_business()
    add_item(shop)
    shop.publish()
    login(client, shop)
    page = client.get(reverse("owner:publish")).content.decode()
    assert "Classic" in page and "Fresh" in page and "Midnight" in page
    client.post(reverse("owner:publish"), {"action": "template", "template": "midnight"})
    shop.refresh_from_db()
    assert shop.template == "midnight"
    html = client.get(f"/shelffolio/{shop.slug}/").content.decode()
    assert "sf-theme-midnight" in html and 'data-bs-theme="dark"' in html


def test_unknown_template_is_refused(client):
    shop = make_business()
    login(client, shop)
    client.post(reverse("owner:publish"), {"action": "template", "template": "../../evil"})
    shop.refresh_from_db()
    assert shop.template == "classic"


# ---------------------------------------------------------------- storefront scoping


def test_storefront_shows_only_that_business(client):
    a, b = make_business("Shop A", "a@example.com"), make_business("Shop B", "b@example.com")
    pa, pb = add_item(a, "ALPHA ITEM"), add_item(b, "BRAVO ITEM")
    a.publish()
    b.publish()
    html = client.get(f"/shelffolio/{a.slug}/shop/").content.decode()
    assert "ALPHA ITEM" in html and "BRAVO ITEM" not in html
    assert client.get(f"/shelffolio/{a.slug}/product/{pb.slug}/").status_code == 404
    assert "BRAVO" not in client.get(f"/shelffolio/{a.slug}/shop/?q=bravo").content.decode()
    assert client.get(f"/shelffolio/{a.slug}/product/{pa.slug}/").status_code == 200


def test_storefront_links_stay_inside_the_business_link(client):
    a = make_business("Shop A", "a@example.com")
    add_item(a, "ALPHA ITEM")
    a.publish()
    html = client.get(f"/shelffolio/{a.slug}/shop/").content.decode()
    assert f'href="/shelffolio/{a.slug}/product/' in html
    assert 'href="/product/' not in html


def test_original_store_lives_under_its_own_link(client):
    original = Business.default()
    add_item(original, "BOND PAPER")
    assert original.is_published and original.template == "classic"
    html = client.get(f"/shelffolio/{original.slug}/shop/").content.decode()
    assert "BOND PAPER" in html and f'href="/shelffolio/{original.slug}/product/' in html
    assert 'href="/product/' not in html


def test_main_site_root_is_the_shelffolio_landing_page(client):
    original = Business.default()
    response = client.get("/")
    html = response.content.decode()
    assert response.status_code == 200 and "Your Storefront." in html
    assert f'href="/shelffolio/{original.slug}/"' in html  # the store is only a link from here
    assert client.get("/signup/").status_code == 200


def test_old_root_addresses_forward_to_the_original_store(client):
    original = Business.default()
    base = f"/shelffolio/{original.slug}"
    for old, new in [
        ("/shop/?q=bond", f"{base}/shop/?q=bond"),
        ("/category/paper/", f"{base}/category/paper/"),
        ("/product/bond-paper/", f"{base}/product/bond-paper/"),
        ("/cart/", f"{base}/cart/"),
        ("/account/login/", f"{base}/account/login/"),
        ("/shelffolio/", "/"),
        ("/shelffolio/signup/", "/signup/"),
    ]:
        r = client.get(old)
        assert r.status_code == 301 and r["Location"] == new, old
    r = client.post("/cart/add/", {"variant": "1"})
    assert r.status_code == 308 and r["Location"] == f"{base}/cart/add/"


def test_business_cannot_take_a_reserved_link(db):
    from catalog.models import unique_business_slug

    assert unique_business_slug("Signup") == "signup-shop"
    assert unique_business_slug("Google") == "google-shop"


def test_unknown_business_is_404(client):
    assert client.get("/shelffolio/nobody-here/").status_code == 404


def test_builder_link_is_in_both_shelffolio_footers(client):
    address = 'href="https://gettoknowgelly.vercel.app/"'
    assert address in client.get("/").content.decode()
    assert address in client.get("/owner/login/").content.decode()
    client.force_login(make_business().owner)
    owner_page = client.get("/owner/").content.decode()
    assert address in owner_page and owner_page.index("Log Out") < owner_page.index(address)
