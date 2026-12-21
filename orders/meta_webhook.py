"""Meta (Facebook Messenger) webhook.

Meta calls this address when someone messages the shop's page. We use it for one thing: learning
who the person is so alerts can be sent to them. A person is "linked" by sending the page a link
code (the owner's code, or an order's code) either by tapping a ready-made m.me link or by
typing it. Every request is checked against META_APP_SECRET, so strangers cannot fake one.
"""

import hashlib
import hmac
import json
import logging

from django.conf import settings
from django.http import HttpResponse, HttpResponseForbidden
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from . import notify
from .models import MessagingContact, Order, OrderSettings

log = logging.getLogger(__name__)
ORDER_PREFIX = "ORD_"


def order_link_ref(order):
    return ORDER_PREFIX + order.token[:20]


def valid_signature(body, header):
    secret = settings.META_APP_SECRET
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[7:])


def _refs(event):
    """Every candidate link code in one messaging event (referral link or typed text)."""
    out = []
    for node in (event.get("referral"), (event.get("postback") or {}).get("referral"), (event.get("message") or {}).get("referral")):
        if node and node.get("ref"):
            out.append(str(node["ref"]).strip())
    text = ((event.get("message") or {}).get("text") or "").strip()
    if text:
        out.append(text.split()[-1] if text.upper().startswith("LINK") else text)
    return out


def _link(channel, sender_id, ref):
    """Connect sender_id to the owner or order the code belongs to. Returns the contact if it matched."""
    ref = ref.strip()
    now = timezone.now()
    if ref.upper().startswith("OWN"):
        s = OrderSettings.objects.filter(link_code__iexact=ref).select_related("business").first()
        if s:
            MessagingContact.objects.filter(business=s.business, channel=channel, audience="owner").exclude(external_id=sender_id).delete()
            c, _ = MessagingContact.objects.get_or_create(
                business=s.business, channel=channel, audience="owner", external_id=sender_id, defaults={"last_inbound_at": now})
            MessagingContact.objects.filter(pk=c.pk).update(last_inbound_at=now)
            return c
    if ref.startswith(ORDER_PREFIX) and len(ref) > len(ORDER_PREFIX) + 8:
        order = Order.objects.filter(token__startswith=ref[len(ORDER_PREFIX):]).select_related("business").first()
        if order:
            c, _ = MessagingContact.objects.get_or_create(
                business=order.business, channel=channel, audience="shopper", order=order, external_id=sender_id,
                defaults={"last_inbound_at": now})
            MessagingContact.objects.filter(pk=c.pk).update(last_inbound_at=now)
            return c
    return None


def _handle(payload, request=None):
    if payload.get("object") != "page":
        return  # only Facebook Page (Messenger) events are used
    channel = "messenger"
    for entry in payload.get("entry", []):
        for event in entry.get("messaging", []):
            sender = (event.get("sender") or {}).get("id")
            if not sender or sender == entry.get("id") or (event.get("message") or {}).get("is_echo"):
                continue  # our own page's messages
            contact = next(filter(None, (_link(channel, sender, ref) for ref in _refs(event))), None)
            # any message from them reopens Meta's 24h window, for all their orders
            MessagingContact.objects.filter(channel=channel, external_id=sender).update(last_inbound_at=timezone.now())
            if contact:
                notify.linked(contact, request)


@csrf_exempt
def meta_webhook(request):
    if request.method == "GET":  # Meta's one-time check when you save the webhook in the developer dashboard
        token = settings.META_VERIFY_TOKEN
        if token and request.GET.get("hub.mode") == "subscribe" and hmac.compare_digest(request.GET.get("hub.verify_token", ""), token):
            return HttpResponse(request.GET.get("hub.challenge", ""), content_type="text/plain")
        return HttpResponseForbidden("Wrong verify token.")
    if request.method != "POST":
        return HttpResponse(status=405)
    if not valid_signature(request.body, request.headers.get("X-Hub-Signature-256", "")):
        return HttpResponseForbidden("Bad signature.")
    try:
        _handle(json.loads(request.body or b"{}"), request)
    except Exception:  # always answer 200 so Meta does not disable the webhook; the error is logged
        log.exception("Could not process a Meta webhook event")
    return HttpResponse("ok")
