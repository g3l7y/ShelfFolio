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
    s.notify_sms, s.notify_sms_to = True, "09171234567"
    s.save()
    order = make_order(client, item)
    assert OwnerNotification.objects.filter(title__contains=order.reference).exists()
    assert any(m.to == ["owner@example.com"] for m in mail.outbox)
    sms = OutboundMessage.objects.get(channel="sms")
    assert sms.result == "not_connected"  # honest: no SMS account is connected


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


def test_track_needs_number_and_phone(client, item):
    order = make_order(client, item)
    fresh = client.__class__()
    bad = fresh.post(sf("order_track"), {"reference": order.reference, "phone": "09990000000"})
    assert bad.status_code == 200 and "could not find" in bad.content.decode()
    good = fresh.post(sf("order_track"), {"reference": order.reference.lower(), "phone": "+63 917 123 4567"})
    assert good.status_code == 200 and sf("order_detail", order.token) in good.content.decode()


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
    assert order.payment_method == "in_person" and order.payment_label == "Pay in person"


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
