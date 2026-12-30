"""Orders: guest checkout, tracking links, the preparing checklist, shopper confirmation,
status rules, notifications, spam guards and store isolation."""

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.core.cache import cache
from django.urls import reverse
from helpers import PW, make_shopper, sf

from catalog import psgc
from catalog.models import Business, Category, Customer, Product, Variant
from dashboard.permissions import OWNER_GROUP
from orders import services
from orders.models import (
    ContactMessage,
    Order,
    OrderItem,
    OrderSettings,
    OutboundMessage,
    OwnerNotification,
)

pytestmark = pytest.mark.django_db
User = get_user_model()


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()


@pytest.fixture
def item():
    cat = Category.objects.create(name="PAPER", slug="paper")
    p = Product.objects.create(name="BOND PAPER", slug="bond-paper", category=cat)
    return Variant.objects.create(product=p, pack_unit="1 REAM", pack_price=Decimal("100.00"), piece_price=Decimal("2.00"))


@pytest.fixture
def owner_client(client):
    group, _ = Group.objects.get_or_create(name=OWNER_GROUP)
    user = User.objects.create_user("boss", password="pw-12345-xyz")
    user.groups.add(group)
    client.force_login(user)
    return client


FORM = {"name": "Ana Cruz", "phone": "0917 123 4567", "fulfilment": "pickup", "notes": "Do you have red pens?"}


def place(client, v, **over):
    client.post(sf("cart_add"), {"variant": v.pk, "mode": "pack", "qty": 2})
    if over.get("fulfilment") == "delivery":
        over.setdefault("province", "Cavite")  # a delivery address needs a province
        if over.get("city") and "barangay" not in over:  # ...and a barangay that belongs to the city
            over["barangay"] = (psgc.barangays(over["province"], over["city"]) or [""])[0]
    resp = client.post(sf("checkout"), {**FORM, **over})
    return resp


def make_order(client, v, **over):
    resp = place(client, v, **over)
    assert resp.status_code == 302, resp.content.decode()[:2000]
    return Order.objects.order_by("-pk").first()


# ---------------------------------------------------------------- guest checkout


def test_guest_can_check_out_without_account(client, item):
    order = make_order(client, item)
    assert order.customer is None
    assert order.status == "in_progress"
    assert order.business == Business.default()
    assert order.items.get().qty == 2 and order.items.get().unit_price == Decimal("100.00")
    assert order.notes.get().body == "Do you have red pens?"
    page = client.get(sf("order_detail", order.token)).content.decode()
    assert order.reference in page and "In Progress" in page
    assert sf("checkout") and client.get(sf("cart")).content.decode().count("BOND PAPER") == 0  # cart emptied


def test_new_order_reaches_owner_inbox_and_email(client, item):
    s = OrderSettings.for_business(Business.default())
    s.notify_email, s.notify_email_to = True, "owner@example.com"
    s.notify_sms, s.notify_sms_to = True, "09171234567"  # left over from before texting was removed
    s.save()
    order = make_order(client, item)
    assert OwnerNotification.objects.filter(title__contains=order.reference).exists()
    assert any(m.to == ["owner@example.com"] for m in mail.outbox)
    assert not OutboundMessage.objects.filter(channel="sms").exists()


def test_shopper_chooses_email_and_gets_it(client, item):
    make_order(client, item, email="ana@example.com", notify_via=["email"])
    assert any(m.to == ["ana@example.com"] and "received" in m.body for m in mail.outbox)


def test_shopper_email_choice_needs_an_email(client, item):
    resp = place(client, item, notify_via=["email"])
    assert resp.status_code == 200 and Order.objects.count() == 0


def test_delivery_inside_and_outside_city(client, item):
    s = OrderSettings.for_business(Business.default())
    s.outside_fee = Decimal("80.00")
    s.save()
    inside = make_order(client, item, fulfilment="delivery", street="1 Main St", city="Dasmarinas City")
    assert inside.is_local and inside.delivery_fee == 0 and inside.estimate == "Same day to 1 day"
    Order.objects.all().delete()
    outside = make_order(client, item, fulfilment="delivery", street="1 Main St", city="Imus")
    assert not outside.is_local and outside.delivery_fee == Decimal("80.00") and outside.estimate == "1 to 2 days"


def test_delivery_requires_address(client, item):
    resp = place(client, item, fulfilment="delivery")
    assert resp.status_code == 200 and Order.objects.count() == 0


def test_local_name_matching():
    s = OrderSettings(local_areas="Dasmariñas City, Cavite")
    for name in ("Dasmariñas", "dasmarinas city", "City of Dasmariñas", "DASMARINAS"):
        assert services.is_local(s, name)
    assert not services.is_local(s, "Imus")


# ---------------------------------------------------------------- tracking and privacy


def test_other_store_cannot_open_order(client, item):
    order = make_order(client, item)
    other = Business.objects.create(name="Other", slug="other", is_published=True)
    url = reverse("storefront:order_detail", args=[other.slug, order.token])
    assert client.get(url).status_code == 404
    assert client.get(sf("order_detail", "wrong-token")).status_code == 404


def test_track_works_when_either_the_number_or_the_phone_is_right(client, item):
    order = make_order(client, item)
    fresh = client.__class__()
    link = sf("order_detail", order.token)
    wrong_phone = fresh.post(sf("order_track"), {"reference": order.reference, "phone": "09990000000"})
    assert wrong_phone.status_code == 200 and link in wrong_phone.content.decode()
    wrong_number = fresh.post(sf("order_track"), {"reference": "ZZZZ-ZZZZ", "phone": "+63 917 123 4567"})
    assert link in wrong_number.content.decode()
    both = fresh.post(sf("order_track"), {"reference": order.reference.lower(), "phone": "+63 917 123 4567"})
    assert link in both.content.decode()
    neither = fresh.post(sf("order_track"), {"reference": "ZZZZ-ZZZZ", "phone": "09990000000"})
    assert "could not find" in neither.content.decode() and link not in neither.content.decode()


def test_track_by_number_or_phone_alone(client, item):
    order = make_order(client, item)
    fresh = client.__class__()
    by_number = fresh.post(sf("my_orders"), {"reference": order.reference})
    assert order.reference in by_number.content.decode()
    by_phone = fresh.post(sf("my_orders"), {"phone": "0917 123 4567"})
    assert order.reference in by_phone.content.decode()
    empty = fresh.post(sf("my_orders"), {})
    assert empty.status_code == 200 and "order number or your mobile number" in empty.content.decode()


def test_track_by_phone_lists_several_orders(client, item):
    first = make_order(client, item)
    second = make_order(client, item)
    fresh = client.__class__()
    page = fresh.post(sf("my_orders"), {"phone": "09171234567"})
    html = page.content.decode()
    assert page.status_code == 200
    assert first.reference in html and second.reference in html
    assert first.token in html and second.token in html


def test_honeypot_is_hidden_by_the_storefront_stylesheet(client):
    # base.html loads only storefront.css, so the hidden-field rule must live there.
    for name in ("my_orders", "contact"):
        assert 'class="sf-hp"' in client.get(sf(name)).content.decode()
    assert ".sf-hp" in open("static/css/storefront.css", encoding="utf-8").read()


def test_guest_my_orders_shows_nothing_until_they_search(client, item):
    order = make_order(client, item)
    assert order.reference not in client.get(sf("my_orders")).content.decode().split('class="sf-panel sf-opanel"', 1)[-1]


def test_order_page_is_not_cached_or_indexed(client, item):
    order = make_order(client, item)
    resp = client.get(sf("order_detail", order.token))
    assert "no-store" in resp["Cache-Control"] and "noindex" in resp["X-Robots-Tag"]


def test_logged_in_shopper_gets_bell_notification(client, item):
    customer = make_shopper(Business.default(), "a@example.com", full_name="Ana")
    client.post(sf("customer_login"), {"username": "a@example.com", "password": PW})
    order = make_order(client, item)
    assert order.customer == customer
    assert customer.notifications.filter(title="We got your order").exists()


# ---------------------------------------------------------------- contact form


def test_no_price_link_goes_to_contact_form(client):
    cat = Category.objects.create(name="X", slug="x")
    p = Product.objects.create(name="NO PRICE THING", slug="no-price-thing", category=cat)
    Variant.objects.create(product=p, pack_unit="1 PC")
    page = client.get(sf("product_detail", p.slug)).content.decode()
    assert 'href="' + sf("contact") + "?product=no-price-thing" in page and "Price not available. Ask the owner." in page


def test_guest_contact_form(client, item):
    resp = client.post(sf("contact"), {"name": "Ben", "phone": "09171234567", "message": "How much?", "product": item.product.slug, "variant": item.pk})
    assert resp.status_code == 302
    msg = ContactMessage.objects.get()
    assert msg.product == item.product and "BOND PAPER" in msg.product_name
    assert OwnerNotification.objects.filter(title__contains="New message").exists()
    assert "BOND PAPER" in client.get(sf("contact") + f"?product={item.product.slug}").content.decode()


def test_contact_form_needs_a_way_to_reply(client):
    resp = client.post(sf("contact"), {"name": "Ben", "message": "hi"})
    assert resp.status_code == 200 and ContactMessage.objects.count() == 0


def test_spam_guards(client, item):
    assert client.post(sf("contact"), {"name": "Bot", "phone": "09171234567", "message": "x", "website": "spam.com"}).status_code == 200
    assert ContactMessage.objects.count() == 0
    for _ in range(4):  # the bot attempt above counted as the first of 5 allowed per hour
        client.post(sf("contact"), {"name": "Ben", "phone": "09171234567", "message": "hi"})
    assert ContactMessage.objects.count() == 4
    client.post(sf("contact"), {"name": "Ben", "phone": "09171234567", "message": "hi"})
    assert ContactMessage.objects.count() == 4  # over the hourly limit: refused


def test_order_submit_rate_limited(client, item):
    for _ in range(8):
        place(client, item)
    count = Order.objects.count()
    assert count == 8
    place(client, item)
    assert Order.objects.count() == 8


# ---------------------------------------------------------------- owner flow


def test_owner_sees_orders_only_of_own_business(owner_client, client, item):
    order = make_order(client, item)
    assert order.reference in owner_client.get(reverse("owner:orders")).content.decode()
    other = Business.objects.create(name="Other", slug="other-2")
    foreign = Order.objects.create(business=other, name="Zed", phone="0917000000", fulfilment="pickup")
    assert foreign.reference not in owner_client.get(reverse("owner:orders")).content.decode()
    assert owner_client.get(reverse("owner:order_detail", args=[foreign.pk])).status_code == 404


def test_orders_need_owner_login(client, item):
    order = make_order(client, item)
    resp = client.get(reverse("owner:order_detail", args=[order.pk]))
    assert resp.status_code == 302 and "login" in resp["Location"]


def set_status(c, order, status):
    return c.post(reverse("owner:order_status", args=[order.pk]), {"status": status}, follow=True)


def test_full_flow_with_added_item_confirmation_and_packing(owner_client, item):
    shopper = owner_client.__class__()
    order = make_order(shopper, item, email="ana@example.com", notify_via=["email"])
    token_url = sf("order_detail", order.token)

    # cannot skip ahead
    set_status(owner_client, order, "packed")
    order.refresh_from_db()
    assert order.status == "in_progress"

    set_status(owner_client, order, "preparing")
    order.refresh_from_db()
    assert order.status == "preparing"
    line = order.items.get()
    assert not line.is_prepared

    # owner adds an item that is not in the catalog
    owner_client.post(reverse("owner:order_add_item", args=[order.pk]), {"name": "Red Gel Pen", "qty": 3, "detail": "0.5mm"})
    extra = order.items.get(name="Red Gel Pen")
    assert extra.variant is None and extra.added_by == "owner"

    # confirmation is not possible until everything is ticked
    owner_client.post(reverse("owner:order_request_confirmation", args=[order.pk]))
    order.refresh_from_db()
    assert order.confirm_state == "none"
    owner_client.post(reverse("owner:order_checklist", args=[order.pk]), {"prepared": [line.pk, extra.pk]})
    owner_client.post(reverse("owner:order_request_confirmation", args=[order.pk]))
    order.refresh_from_db()
    assert order.confirm_state == "requested"
    ask = [m for m in mail.outbox if "confirm" in m.subject.lower()][-1]
    assert "Red Gel Pen" in ask.body  # shopper is told which item was added

    # still cannot pack: shopper has not confirmed
    set_status(owner_client, order, "packed")
    order.refresh_from_db()
    assert order.status == "preparing"

    # shopper sees the added item and the confirm box
    page = shopper.get(token_url).content.decode()
    assert "Red Gel Pen" in page and "Please Confirm Your Order" in page

    # declining needs a reason
    shopper.post(sf("order_confirm", order.token), {"decision": "decline", "reason": "  "})
    order.refresh_from_db()
    assert order.confirm_state == "requested"
    shopper.post(sf("order_confirm", order.token), {"decision": "decline", "reason": "I don't want the pens"})
    order.refresh_from_db()
    assert order.confirm_state == "declined"
    assert OwnerNotification.objects.filter(body__contains="I don't want the pens").exists()
    assert order.notes.filter(body__contains="I don't want the pens").exists()

    # owner removes the item, asks again, shopper accepts
    owner_client.post(reverse("owner:order_remove_item", args=[order.pk, extra.pk]))
    owner_client.post(reverse("owner:order_request_confirmation", args=[order.pk]))
    order.refresh_from_db()
    assert order.confirm_state == "requested"
    shopper.post(sf("order_confirm", order.token), {"decision": "accept"})
    order.refresh_from_db()
    assert order.confirm_state == "accepted"

    # now, and only now, it can be packed; pickup orders go to Ready for Pickup, not On Delivery
    set_status(owner_client, order, "packed")
    order.refresh_from_db()
    assert order.status == "packed"
    set_status(owner_client, order, "on_delivery")
    order.refresh_from_db()
    assert order.status == "packed"
    set_status(owner_client, order, "ready_for_pickup")
    set_status(owner_client, order, "delivered")
    order.refresh_from_db()
    assert order.status == "delivered"
    assert [h.new_status for h in order.history.all()] == ["in_progress", "preparing", "packed", "ready_for_pickup", "delivered"]


def test_delivery_order_uses_on_delivery(owner_client, item):
    order = make_order(owner_client.__class__(), item, fulfilment="delivery", street="1 A St", city="Dasmariñas")
    labels = lambda: [v for v, *_ in order.next_statuses()]  # noqa: E731
    set_status(owner_client, order, "preparing")
    order.refresh_from_db()
    order.items.update(is_prepared=True)
    order.confirm_state = "accepted"
    order.save()
    set_status(owner_client, order, "packed")
    order.refresh_from_db()
    assert "on_delivery" in labels() and "ready_for_pickup" not in labels()


def test_shopper_can_add_until_confirmed_then_not(owner_client, item):
    shopper = owner_client.__class__()
    order = make_order(shopper, item)
    shopper.post(sf("order_add", order.token), {"item_name": "Glue", "qty": 2, "note": "thanks"})
    assert order.items.filter(name="Glue", added_by="shopper").exists()
    set_status(owner_client, order, "preparing")
    order.items.update(is_prepared=True)
    order.confirm_state = "accepted"
    order.save()
    shopper.post(sf("order_add", order.token), {"item_name": "Tape", "qty": 1})
    assert not order.items.filter(name="Tape").exists()


def test_adding_after_ask_resets_confirmation(owner_client, item):
    shopper = owner_client.__class__()
    order = make_order(shopper, item)
    set_status(owner_client, order, "preparing")
    order.items.update(is_prepared=True)
    owner_client.post(reverse("owner:order_request_confirmation", args=[order.pk]))
    order.refresh_from_db()
    assert order.confirm_state == "requested"
    shopper.post(sf("order_add", order.token), {"item_name": "Glue", "qty": 1})
    order.refresh_from_db()
    assert order.confirm_state == "none"


def test_shopper_cancel_until_packed(owner_client, item):
    shopper = owner_client.__class__()
    order = make_order(shopper, item)
    shopper.post(sf("order_cancel", order.token), {"reason": "changed my mind"})
    order.refresh_from_db()
    assert order.status == "cancelled"
    assert OwnerNotification.objects.filter(title__contains="cancelled").exists()

    Order.objects.all().delete()
    order = make_order(shopper, item)
    order.status = "packed"
    order.save()
    shopper.post(sf("order_cancel", order.token))
    order.refresh_from_db()
    assert order.status == "packed"


def test_owner_settings_page_saves_channels(owner_client):
    url = reverse("owner:account_preferences")
    resp = owner_client.post(url, {"allow_pickup": "on", "local_areas": "Dasmariñas City", "local_fee": "0", "local_estimate": "Same day", "outside_estimate": "1 to 2 days", "pickup_estimate": "Same day", "pickup_address": "12 Rizal St, Dasmariñas", "pickup_hours": "9 AM to 6 PM", "outside_fee": "60", "notify_email": "on"})
    assert resp.status_code == 200  # email address missing: stays on the page with an error
    resp = owner_client.post(url, {"allow_pickup": "on", "local_areas": "Dasmariñas City", "local_fee": "0", "local_estimate": "Same day", "outside_estimate": "1 to 2 days", "pickup_estimate": "Same day", "pickup_address": "12 Rizal St, Dasmariñas", "pickup_hours": "9 AM to 6 PM", "outside_fee": "60", "notify_email": "on", "notify_email_to": "me@example.com"})
    assert resp.status_code == 302
    s = OrderSettings.for_business(Business.default())
    assert s.notify_email and s.outside_fee == Decimal("60") and not s.allow_delivery


def test_email_failure_never_breaks_order(client, item, settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    settings.EMAIL_HOST = "127.0.0.1"
    settings.EMAIL_PORT = 1  # nothing listens here
    resp = place(client, item, email="ana@example.com", notify_via=["email"])
    assert resp.status_code == 302
    assert OutboundMessage.objects.filter(channel="email", result="failed").exists()


# ---------------------------------------------------------------- delivery and payment rules by location


def _settings(**kw):
    s = OrderSettings.for_business(Business.default())
    for k, v in kw.items():
        setattr(s, k, v)
    s.save()
    return s


def test_home_area_delivery_is_cash_on_delivery_by_the_store(client, item):
    order = make_order(client, item, fulfilment="delivery", street="1 A St", city="Dasmariñas")
    assert order.payment_method == "cod" and order.delivery_by == "owner"


def test_pickup_is_pay_in_person(client, item):
    order = make_order(client, item)
    assert order.payment_method == "in_person" and order.payment_label == "Pay in Person"


def test_outside_with_platform_and_online_required(client, item):
    _settings(outside_delivered_by="platform", delivery_platform="Lalamove", accept_online=True, accept_cod=False)
    order = make_order(client, item, fulfilment="delivery", street="1 A St", city="Imus")
    assert order.delivery_by == "platform" and order.delivery_platform == "Lalamove"
    assert order.payment_method == "online"
    assert "Lalamove" in order.delivery_label


def test_outside_cod_only_rejects_online_choice(client, item):
    _settings(accept_online=False, accept_cod=True, outside_pay_note="Lalamove hands me the cash later.")
    resp = place(client, item, fulfilment="delivery", street="1 A St", city="Imus", payment="online")
    assert resp.status_code == 200 and Order.objects.count() == 0
    order = make_order(client, item, fulfilment="delivery", street="1 A St", city="Imus", payment="cod")
    assert order.payment_method == "cod" and "Lalamove" not in order.delivery_platform
    assert order.payment_note == "Lalamove hands me the cash later."


def test_outside_either_lets_shopper_choose(client, item):
    _settings(accept_online=True, accept_cod=True)
    order = make_order(client, item, fulfilment="delivery", street="1 A St", city="Imus", payment="online")
    assert order.payment_method == "online"


def test_blocked_outside_limit_shows_friendly_message(client, item):
    _settings(allow_outside=False)
    resp = place(client, item, fulfilment="delivery", street="1 A St", city="Manila", province="Metro Manila")
    assert resp.status_code == 200 and Order.objects.count() == 0
    body = resp.content.decode()
    assert "can't deliver to that address" in body and "Pickup" in body and "Contact the owner" in body
    # pickup still works
    assert make_order(client, item).is_pickup


def test_ticked_allows_outside_and_unticked_blocks(client, item):
    _settings(allow_outside=True)
    assert make_order(client, item, fulfilment="delivery", street="1 A", city="Cebu City", province="Cebu").pk
    Order.objects.all().delete()
    _settings(allow_outside=False)
    assert place(client, item, fulfilment="delivery", street="1 A", city="Cebu City", province="Cebu").status_code == 200
    assert Order.objects.count() == 0
    assert make_order(client, item, fulfilment="delivery", street="1 A", city="Dasmariñas City").pk  # inside is fine


def test_owner_settings_validation_and_save(owner_client):
    url = reverse("owner:account_preferences")
    base = {"allow_pickup": "on", "allow_delivery": "on", "local_areas": "Dasmariñas City", "local_fee": "0", "local_estimate": "x",
            "outside_estimate": "y", "pickup_estimate": "z", "pickup_address": "12 Rizal St", "pickup_hours": "9 to 6"}
    resp = owner_client.post(url, {**base, "allow_outside": "on", "outside_delivered_by": "platform", "delivery_platform": "", "accept_cod": "on"})
    assert resp.status_code == 200  # needs a platform name and a note on how cash is passed on
    resp = owner_client.post(url, {**base, "outside_delivered_by": "platform",
                                   "delivery_platform": "Lalamove", "accept_cod": "on", "outside_pay_note": "They give me the cash."})
    assert resp.status_code == 302
    s = OrderSettings.for_business(Business.default())
    assert (s.allow_outside, s.delivery_platform, s.accept_cod, s.accept_online) == (False, "Lalamove", True, False)
    assert owner_client.get(url).status_code == 200


def test_order_pages_show_labels(client, owner_client, item):
    _settings(outside_delivered_by="platform", delivery_platform="Lalamove", accept_online=True, accept_cod=False)
    order = make_order(client, item, fulfilment="delivery", street="1 A St", city="Imus")
    page = client.get(sf("order_detail", order.token)).content.decode()
    assert "Delivery through Lalamove" in page and "nothing is charged on this website" in page
    owner_page = owner_client.get(reverse("owner:order_detail", args=[order.pk])).content.decode()
    assert "pay online first" in owner_page.lower() and "does not book it" in owner_page


# ---------------------------------------------------------------- pickup details


def test_pickup_on_requires_address_and_hours(owner_client):
    url = reverse("owner:account_preferences")
    base = {"allow_pickup": "on", "allow_delivery": "on", "local_areas": "Dasmariñas City", "local_fee": "0", "local_estimate": "x",
            "outside_estimate": "y", "pickup_estimate": "z"}
    resp = owner_client.post(url, base)
    assert resp.status_code == 200 and b"address where shoppers collect" in resp.content and b"pickup hours" in resp.content
    # pickup off: no address needed
    resp = owner_client.post(url, {k: v for k, v in base.items() if k != "allow_pickup"})
    assert resp.status_code == 302


def test_shopper_sees_pickup_address_everywhere(client, item, mailoutbox):
    _settings(pickup_address="12 Rizal St, Dasmariñas", pickup_hours="Mon-Sat 9 AM to 6 PM", pickup_notes="Ask for Ana")
    client.post(sf("cart_add"), {"variant": item.pk, "mode": "pack", "qty": 1})
    page = client.get(sf("checkout")).content.decode()
    assert "12 Rizal St" in page and "Mon-Sat 9 AM to 6 PM" in page
    resp = client.post(sf("checkout"), {**FORM, "email": "ana@example.com", "notify_via": ["email"]})
    order = Order.objects.get()
    track = client.get(sf("order_detail", order.token)).content.decode()
    assert "12 Rizal St" in track and "Ask for Ana" in track
    assert any("12 Rizal St" in m.body and "Mon-Sat" in m.body for m in mailoutbox if "ana@example.com" in m.to)


def test_owner_banner_when_pickup_on_without_address(owner_client):
    _settings(allow_pickup=True, pickup_address="")
    page = owner_client.get(reverse("owner:dashboard")).content.decode()
    assert "aren't told where to collect" in page
    _settings(pickup_address="12 Rizal St")
    assert "aren't told where to collect" not in owner_client.get(reverse("owner:dashboard")).content.decode()


def test_at_least_one_outside_payment_must_be_ticked(owner_client):
    url = reverse("owner:account_preferences")
    base = {"allow_pickup": "on", "allow_delivery": "on", "local_areas": "Dasmariñas City", "local_fee": "0", "local_estimate": "x",
            "outside_estimate": "y", "pickup_estimate": "z", "pickup_address": "12 Rizal St", "pickup_hours": "9 to 6", "allow_outside": "on"}
    resp = owner_client.post(url, base)
    assert resp.status_code == 200 and b"Tick at least one" in resp.content
    assert owner_client.post(url, {**base, "accept_online": "on"}).status_code == 302


def test_owner_preferences_page_has_province_then_city_picker(owner_client):
    page = owner_client.get(reverse("owner:account_preferences")).content.decode()
    assert 'id="area-picker"' in page and "/psgc/provinces/" in page and "/psgc/cities/" in page
    assert "area-picker.js" in page


def test_online_payment_inside_the_area_is_an_owner_choice(client, item):
    s = OrderSettings.for_business(Business.default())
    assert [v for v, _ in services.assess(s, "delivery", "Dasmariñas City", "Cavite")["pay_options"]] == ["cod"]
    s.accept_online_local = True
    s.save()
    assert [v for v, _ in services.assess(s, "delivery", "Dasmariñas City", "Cavite")["pay_options"]] == ["cod", "online"]
    assert [v for v, _ in services.assess(s, "pickup", "")["pay_options"]] == ["in_person", "online"]
    resp = place(client, item, fulfilment="delivery", street="1 Rizal St", city="City of Dasmariñas", payment="online")
    assert resp.status_code == 302
    assert Order.objects.get().payment_method == "online"


def test_order_page_shows_the_placed_popup_once_with_labels_and_copy_buttons(client, item):
    resp = place(client, item)
    page = client.get(resp["Location"]).content.decode()
    order = Order.objects.get()
    assert 'id="placed-dialog"' in page and "Order placed!" in page
    assert "Order number" in page and "Messenger code" not in page and 'data-copy="#pop-ref"' in page and 'data-copy="#order-ref"' in page
    assert order.reference in page
    assert 'id="placed-dialog"' not in client.get(resp["Location"]).content.decode()  # only right after checkout


def test_item_suggestions_for_shopper_and_owner(client, owner_client, item):
    found = client.get(sf("item_suggest"), {"q": "bond"}).json()["results"]
    assert found and found[0]["name"] == "BOND PAPER"
    assert client.get(sf("item_suggest"), {"q": "zzzz"}).json()["results"] == []
    assert owner_client.get(reverse("owner:item_suggest"), {"q": "bond"}).json()["results"][0]["name"] == "BOND PAPER"


def test_shopper_and_owner_adds_keep_the_unit(client, owner_client, item):
    resp = place(client, item)
    order = Order.objects.get()
    client.post(sf("order_add", order.token), {"item_name": "Red pens", "qty": "3", "unit": "boxes"})
    added = order.items.get(name="Red pens")
    assert added.qty == 3 and added.detail == "boxes"
    owner_client.post(reverse("owner:order_add_item", args=[order.pk]), {"name": "Glue", "qty": "2", "unit": "bottles", "detail": "Big"})
    assert order.items.get(name="Glue").detail == "Big, bottles"


def test_shop_products_get_their_price_and_other_items_wait_for_the_owner(client, owner_client, item):
    resp = place(client, item)
    order = Order.objects.get()
    # a product the shopper picked from the suggestions: priced from the catalog
    client.post(sf("order_add", order.token), {"item_name": "BOND PAPER", "qty": "2", "unit": "ream", "variant": str(item.pk)})
    known = order.items.get(name="BOND PAPER", added_by="shopper")
    assert known.variant_id == item.pk and known.unit_price == Decimal("100.00") and known.line_total == Decimal("200.00")
    # typing the exact name of a one-size product is enough too
    client.post(sf("order_add", order.token), {"item_name": "bond paper", "qty": "1"})
    assert order.items.filter(variant=item, added_by="shopper").count() == 2
    # something the shop does not have: no price until the owner sets it
    client.post(sf("order_add", order.token), {"item_name": "Gift wrap", "qty": "1"})
    unknown = order.items.get(name="Gift wrap")
    assert unknown.unit_price is None and unknown.variant_id is None
    page = client.get(sf("order_detail", order.token)).content.decode()
    assert "Price to be set by the store" in page
    set_url = reverse("owner:order_item_price", args=[order.pk, unknown.pk])
    assert owner_client.post(set_url, {f"price_{unknown.pk}": "abc"}).status_code == 302
    unknown.refresh_from_db()
    assert unknown.unit_price is None
    owner_client.post(set_url, {f"price_{unknown.pk}": "45.5"})
    unknown.refresh_from_db()
    assert unknown.unit_price == Decimal("45.50")
    # the owner's own adds: catalog price by default, a typed price wins
    owner_client.post(reverse("owner:order_add_item", args=[order.pk]), {"name": "BOND PAPER", "qty": "1", "variant": str(item.pk)})
    assert order.items.filter(added_by="owner", name="BOND PAPER").get().unit_price == Decimal("100.00")
    owner_client.post(reverse("owner:order_add_item", args=[order.pk]), {"name": "BOND PAPER", "qty": "1", "variant": str(item.pk), "unit_price": "90"})
    assert order.items.filter(added_by="owner", unit_price=Decimal("90.00")).exists()


def test_typed_names_still_find_the_catalog_product(client, owner_client, item):
    place(client, item)
    order = Order.objects.get()
    pack = Variant.objects.create(product=item.product, pack_unit="1 CASE", pack_price=Decimal("900.00"), piece_price=Decimal("2.00"))
    # case, spacing and a "(1 REAM)" tail do not stop the match; the size in brackets picks the variant
    client.post(sf("order_add", order.token), {"item_name": "  bond   paper (1 case) ", "qty": "1", "unit": "case"})
    got = order.items.get(added_by="shopper")
    assert got.variant_id == pack.pk and got.unit_price == Decimal("900.00") and got.name == "BOND PAPER"
    # the owner's add works the same way
    owner_client.post(reverse("owner:order_add_item", args=[order.pk]), {"name": "Bond Paper (1 ream)", "qty": "1", "unit": "ream"})
    mine = order.items.get(added_by="owner")
    assert mine.variant_id == item.pk and mine.unit_price == Decimal("100.00")
    # two sizes and nothing to tell them apart: stays unpriced rather than guessing
    client.post(sf("order_add", order.token), {"item_name": "BOND PAPER", "qty": "1"})
    assert order.items.filter(added_by="shopper").exclude(pk=got.pk).get().variant_id is None


def test_shopper_confirms_receipt_or_reports_a_problem(client, owner_client, item):
    place(client, item)
    order = Order.objects.get()
    url = sf("order_received", order.token)
    client.post(url, {"decision": "received"})  # too early: nothing changes
    order.refresh_from_db()
    assert order.receipt_state == ""
    order.status = Order.Status.DELIVERED
    order.save()
    page = client.get(sf("order_detail", order.token)).content.decode()
    assert "Not Received or Problem" in page
    client.post(url, {"decision": "problem", "reason": ""})  # a reason is needed
    order.refresh_from_db()
    assert order.receipt_state == ""
    assert "Select all items" in client.get(sf("order_detail", order.token)).content.decode()
    line = order.items.first()
    client.post(url, {"decision": "problem", "items": [str(line.pk)], "reason": "the box was wet"})
    order.refresh_from_db()
    assert order.receipt_state == "problem"
    assert order.notes.filter(body__contains="Not received:").filter(body__contains=line.name).filter(body__contains="the box was wet").exists()
    assert "reported a problem" in owner_client.get(reverse("owner:order_detail", args=[order.pk])).content.decode()
    # the buttons are gone while the store looks into it
    assert "Not Received or Problem" not in client.get(sf("order_detail", order.token)).content.decode()
    client.post(url, {"decision": "received"})
    order.refresh_from_db()
    assert order.receipt_state == "problem"
    owner_client.post(reverse("owner:order_problem", args=[order.pk]), {"action": "resolved"})
    assert "Not Received or Problem" in client.get(sf("order_detail", order.token)).content.decode()
    client.post(url, {"decision": "received"})
    order.refresh_from_db()
    assert order.receipt_state == "received"


def test_owner_answers_a_reported_problem(client, owner_client, item):
    place(client, item)
    order = Order.objects.get()
    order.status, order.receipt_state = Order.Status.DELIVERED, "problem"
    order.save()
    url = reverse("owner:order_problem", args=[order.pk])
    page = owner_client.get(reverse("owner:order_detail", args=[order.pk])).content.decode()
    assert "Send the item again" in page and "Refund" in page
    owner_client.post(url, {"action": "resend", "note": ""})  # says nothing about what to send: ignored
    order.refresh_from_db()
    assert order.receipt_state == "problem"
    owner_client.post(url, {"action": "resend", "note": "2 notebooks"})
    order.refresh_from_db()
    assert order.receipt_state == "resending" and order.notes.filter(body__contains="2 notebooks").exists()
    order.receipt_state = "problem"
    order.save()
    owner_client.post(url, {"action": "refund", "amount": "abc"})
    order.refresh_from_db()
    assert order.receipt_state == "problem"
    owner_client.post(url, {"action": "refund", "amount": "120.5"})
    order.refresh_from_db()
    assert order.receipt_state == "refunded" and order.notes.filter(body__contains="120.50").exists()
    page = client.get(sf("order_detail", order.token)).content.decode()
    assert "I Got My Refund" in page and "Not Or Problem" not in page and "Not Received or Problem" not in page
    client.post(sf("order_refund", order.token), {"decision": "notyet"})
    order.refresh_from_db()
    assert order.receipt_state == "refunded" and order.notes.filter(body__contains="not received my refund").exists()
    client.post(sf("order_received", order.token), {"decision": "received"})  # not allowed while a refund is open
    order.refresh_from_db()
    assert order.receipt_state == "refunded"
    client.post(sf("order_refund", order.token), {"decision": "got"})
    order.refresh_from_db()
    assert order.receipt_state == "refunddone"


def test_paid_online_then_added_items_the_shopper_chooses_how_to_pay(client, owner_client, item):
    place(client, item)
    order = Order.objects.get()
    order.payment_method = "online"
    order.status, order.confirm_state = Order.Status.PREPARING, Order.Confirm.ACCEPTED
    order.save()
    assert not order.needs_extra_payment  # nothing was added
    OrderItem.objects.create(order=order, name="Glue", qty=1, unit_price=Decimal("5"), added_by=OrderItem.AddedBy.OWNER)
    order = Order.objects.get()
    assert order.needs_extra_payment and not order.can_pack
    page = client.get(sf("order_detail", order.token)).content.decode()
    assert "How will you pay for the added items?" in page
    client.post(sf("order_extra_payment", order.token), {"method": "nonsense"})
    order.refresh_from_db()
    assert order.extra_payment == ""
    method = services.assess(OrderSettings.for_business(order.business), order.fulfilment, order.city, order.province)["pay_options"][0][0]
    client.post(sf("order_extra_payment", order.token), {"method": method})
    order.refresh_from_db()
    assert order.extra_payment == method and not order.needs_extra_payment
