"""SMS (Semaphore) and Messenger (Meta) alerts: real requests are built correctly,
refusals are recorded honestly, the webhook is signed, and nothing is faked."""

import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal

import pytest
import requests
from django.core.cache import cache
from django.utils import timezone
from helpers import sf

from catalog.models import Business, Category, Product, Variant
from orders import channels, notify
from orders.models import MessagingContact, Order, OrderItem, OrderSettings, OutboundMessage

pytestmark = pytest.mark.django_db


class FakeResp:
    def __init__(self, status=200, payload=None):
        self.status_code, self._p, self.text = status, payload, str(payload)

    def json(self):
        if self._p is None:
            raise ValueError
        return self._p


@pytest.fixture(autouse=True)
def _clear(settings):
    cache.clear()
    settings.SMS_PROVIDER = "none"
    for k in ("SEMAPHORE_API_KEY", "META_PAGE_ACCESS_TOKEN", "META_PAGE_ID", "META_APP_SECRET", "META_VERIFY_TOKEN"):
        setattr(settings, k, "")


@pytest.fixture
def calls(monkeypatch):
    log = []

    def post(url, **kw):
        log.append((url, kw))
        return post.response

    post.response = FakeResp(200, [{"status": "Pending"}])
    monkeypatch.setattr(requests, "post", post)
    return log, post


def test_phone_numbers_become_semaphore_format():
    for raw in ("0917 123 4567", "+63 917 123 4567", "9171234567", "639171234567"):
        assert channels.normalize_ph_number(raw) == "639171234567"
    assert channels.normalize_ph_number("12345") is None


def test_sms_sends_for_real_with_key(settings, calls):
    log, _ = calls
    settings.SMS_PROVIDER, settings.SEMAPHORE_API_KEY = "semaphore", "k3y"
    biz = Business.default()
    notify._send(biz, None, "owner", "sms", "09171234567", "s", "Hello")
    url, kw = log[0]
    assert url == "https://api.semaphore.co/api/v4/messages"
    assert kw["data"]["number"] == "639171234567" and kw["data"]["apikey"] == "k3y" and kw["data"]["message"] == "Hello"
    assert OutboundMessage.objects.get().result == "sent"


def test_sms_refusal_is_failed_and_key_never_stored(settings, calls):
    log, post = calls
    settings.SMS_PROVIDER, settings.SEMAPHORE_API_KEY = "semaphore", "k3y"
    post.response = FakeResp(403, {"apikey": ["Invalid k3y"]})
    notify._send(Business.default(), None, "owner", "sms", "09171234567", "s", "Hello")
    m = OutboundMessage.objects.get()
    assert m.result == "failed" and "k3y" not in m.detail


def test_sms_without_key_is_not_connected_and_makes_no_request(calls):
    log, _ = calls
    notify._send(Business.default(), None, "owner", "sms", "09171234567", "s", "Hello")
    assert log == [] and OutboundMessage.objects.get().result == "not_connected"


def test_sms_bad_number_fails(settings, calls):
    settings.SMS_PROVIDER, settings.SEMAPHORE_API_KEY = "semaphore", "k3y"
    notify._send(Business.default(), None, "owner", "sms", "123", "s", "Hello")
    assert OutboundMessage.objects.get().result == "failed"


def test_status_reads_real_config(settings):
    assert channels.status("sms")[0] == "off" and channels.status("messenger")[0] == "off"
    settings.SMS_PROVIDER, settings.SEMAPHORE_API_KEY = "semaphore", "x"
    assert channels.status("sms")[0] == "connected"
    settings.META_PAGE_ACCESS_TOKEN = "t"
    assert channels.status("messenger")[0] == "partial"
    settings.META_APP_SECRET, settings.META_VERIFY_TOKEN = "s", "v"
    assert channels.status("messenger")[0] == "connected"


def meta_on(settings):
    settings.META_PAGE_ACCESS_TOKEN, settings.META_PAGE_ID = "tok", "123"
    settings.META_APP_SECRET, settings.META_VERIFY_TOKEN = "sec", "ver"


def signed(client, payload, secret="sec"):
    body = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/webhooks/meta/", data=body, content_type="application/json", headers={"X-Hub-Signature-256": sig})


def test_webhook_verification(client, settings):
    meta_on(settings)
    ok = client.get("/webhooks/meta/", {"hub.mode": "subscribe", "hub.verify_token": "ver", "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.content == b"42"
    assert client.get("/webhooks/meta/", {"hub.mode": "subscribe", "hub.verify_token": "bad", "hub.challenge": "42"}).status_code == 403


def test_webhook_rejects_unsigned_and_wrongly_signed(client, settings):
    meta_on(settings)
    assert client.post("/webhooks/meta/", data="{}", content_type="application/json").status_code == 403
    assert signed(client, {}, secret="wrong").status_code == 403


def test_webhook_without_app_secret_rejects_everything(client):
    assert signed(client, {}).status_code == 403


def test_owner_links_by_code_and_gets_real_messenger_alert(client, settings, calls):
    log, _ = calls
    meta_on(settings)
    biz = Business.default()
    s = OrderSettings.for_business(biz)
    code = s.ensure_link_code()
    s.notify_messenger, s.messenger_handle = True, "gelly"
    s.save()
    ev = {"object": "page", "entry": [{"id": "123", "messaging": [{"sender": {"id": "PSID1"}, "message": {"text": f"LINK {code}"}}]}]}
    assert signed(client, ev).status_code == 200
    assert MessagingContact.objects.get().external_id == "PSID1"
    notify.to_owner(biz, "New order", "Body")
    url, kw = [c for c in log if "graph.facebook.com" in c[0]][-1]  # the first one confirms the link
    assert url.endswith("/123/messages")
    assert kw["json"]["recipient"] == {"id": "PSID1"} and kw["params"]["access_token"] == "tok"
    assert [m.result for m in OutboundMessage.objects.filter(channel="messenger")] == ["sent", "sent"]


def test_unlinked_person_is_not_connected_not_sent(settings, calls):
    log, _ = calls
    meta_on(settings)
    notify._send(Business.default(), None, "owner", "messenger", "gelly", "s", "hi")
    m = OutboundMessage.objects.get()
    assert m.result == "not_connected" and "Not linked" in m.detail and log == []


def test_after_24_hours_reply_is_not_attempted(settings, calls):
    log, _ = calls
    meta_on(settings)
    biz = Business.default()
    MessagingContact.objects.create(business=biz, channel="messenger", audience="owner", external_id="P",
                                    last_inbound_at=timezone.now() - timedelta(hours=30))
    notify._send(biz, None, "owner", "messenger", "gelly", "s", "hi")
    assert OutboundMessage.objects.get().result == "not_connected" and log == []


def test_meta_error_recorded_as_failed(settings, calls):
    log, post = calls
    meta_on(settings)
    biz = Business.default()
    MessagingContact.objects.create(business=biz, channel="messenger", audience="owner", external_id="P")
    post.response = FakeResp(400, {"error": {"code": 190, "message": "Invalid OAuth tok"}})
    notify._send(biz, None, "owner", "messenger", "gelly", "s", "hi")
    m = OutboundMessage.objects.get()
    assert m.result == "failed" and "190" in m.detail and "tok" not in m.detail.replace("Invalid OAuth ***", "")


def test_shopper_links_order_by_ref_and_gets_messenger(client, settings, calls):
    log, _ = calls
    meta_on(settings)
    cat = Category.objects.create(name="P", slug="p")
    prod = Product.objects.create(name="X", slug="x", category=cat)
    Variant.objects.create(product=prod, pack_unit="1", pack_price=Decimal("10"), piece_price=Decimal("1"))
    biz = Business.default()
    order = Order.objects.create(business=biz, name="Ana", phone="09171234567", fulfilment="pickup", messenger="ana", notify_via="messenger")
    from orders.meta_webhook import order_link_ref
    ev = {"object": "page", "entry": [{"id": "123", "messaging": [{"sender": {"id": "IG9"}, "referral": {"ref": order_link_ref(order)}}]}]}
    assert signed(client, ev).status_code == 200
    c = MessagingContact.objects.get()
    assert c.channel == "messenger" and c.order == order and c.audience == "shopper"
    notify.status_changed(order)
    assert any(kw["json"]["recipient"]["id"] == "IG9" for _u, kw in log)


def test_wrong_code_links_nobody(client, settings):
    meta_on(settings)
    ev = {"object": "page", "entry": [{"id": "123", "messaging": [{"sender": {"id": "X"}, "message": {"text": "ORD_nonsensecode123456789"}}]}]}
    assert signed(client, ev).status_code == 200
    assert not MessagingContact.objects.exists()


def test_order_settings_page_shows_status_and_link(client, settings, django_user_model):
    from django.contrib.auth.models import Group

    from dashboard.permissions import OWNER_GROUP
    group, _ = Group.objects.get_or_create(name=OWNER_GROUP)
    u = django_user_model.objects.create_user("boss", password="pw-12345-xyz")
    u.groups.add(group)
    client.force_login(u)
    from django.urls import reverse
    page = client.get(reverse("owner:account_preferences")).content.decode()
    assert "Not connected" in page
    meta_on(settings)
    page = client.get(reverse("owner:account_preferences")).content.decode()
    assert "Connected" in page and "https://m.me/123?ref=OWN" in page


def test_connecting_sends_order_details_and_later_updates_use_the_template(client, settings, calls):
    log, _ = calls
    meta_on(settings)
    biz = Business.default()
    order = Order.objects.create(business=biz, name="Ana", phone="09171234567", fulfilment="pickup", notify_via="messenger")
    OrderItem.objects.create(order=order, name="Bond paper", qty=2, unit_price=Decimal("10"))
    from orders.meta_webhook import order_link_ref
    ev = {"object": "page", "entry": [{"id": "123", "messaging": [{"sender": {"id": "P7"}, "postback": {"referral": {"ref": order_link_ref(order)}}}]}]}
    assert signed(client, ev).status_code == 200
    first = log[-1][1]["json"]
    assert first["messaging_type"] == "RESPONSE" and "2 x Bond paper" in first["message"]["text"]
    assert "Total: PHP 20.00" in first["message"]["text"]
    MessagingContact.objects.update(last_inbound_at=timezone.now() - timedelta(hours=30))
    notify.status_changed(order)
    later = log[-1][1]["json"]
    assert later["messaging_type"] == "UTILITY"
    assert later["message"]["template"]["name"] == settings.META_UTILITY_TEMPLATE
    values = [p["text"] for p in later["message"]["template"]["components"][0]["parameters"]]
    assert values[0] == order.reference.replace("#", "") and order.token in values[2]


def test_privacy_page_is_public(client):
    assert b"Messenger" in client.get("/privacy/").content
