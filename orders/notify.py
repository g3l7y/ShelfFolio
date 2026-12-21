"""Notifications for orders, in one place.

A *channel* delivers one message to one person. Three things are always real:
  - the Notifications page of the owner (OwnerNotification),
  - the bell of a logged-in shopper (catalog.Notification),
  - email (Django's mail system: printed in the terminal while developing, SMTP in production).

Text message (SMS, Semaphore), Messenger (Meta Graph API) are real senders in
`orders/channels.py`. They work once their keys are in .env (see docs/messaging-setup.md). Without
keys, or when a person cannot be reached yet, the attempt is written to OutboundMessage as
"not connected" and the owner page shows click-to-open links (tel:, sms:, m.me, mailto:).
Nothing is ever reported as sent when it was not.
"""

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.urls import reverse

from catalog import credentials
from catalog.models import Notification

from . import channels
from .models import MessagingContact, OrderSettings, OutboundMessage, OwnerNotification

log = logging.getLogger(__name__)

SHOPPER_CHANNELS = [
    ("email", "Email"),
    ("sms", "Text message (SMS)"),
    ("messenger", "Facebook Messenger"),
]
R = OutboundMessage.Result


NotConnected = channels.NotConnected
PROVIDERS = channels.PROVIDERS  # kept so tests can swap a provider


def _provider(channel):
    return channels.provider_for(channel)


def _record(business, order, audience, channel, recipient, subject, body, result, detail=""):
    OutboundMessage.objects.create(
        business=business, order=order, audience=audience, channel=channel,
        recipient=recipient[:200], subject=subject[:200], body=body, result=result, detail=detail[:300],
    )


def _contact(business, order, audience, channel):
    """The linked Messenger contact for the owner or for this order, if there is one."""
    qs = MessagingContact.objects.filter(business=business, channel=channel, audience=audience)
    if audience != "shopper":
        return qs.filter(order__isnull=True).first()
    contact = qs.filter(order=order).first()
    if contact is None and order.customer_id:  # a shopper with an account only has to connect once
        contact = qs.filter(order__customer_id=order.customer_id).first()
    return contact


def _send(business, order, audience, channel, recipient, subject, body, template_params=None):
    if not recipient:
        return
    try:
        if channel == "email":
            send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [recipient], fail_silently=False)
        elif channel == "messenger":
            contact = _contact(business, order, audience, channel)
            provider = _provider(channel)
            if contact is None:
                provider.send("", subject, body)  # raises NotConnected with the right reason
            provider.send(contact.external_id, subject, body, last_inbound_at=contact.last_inbound_at,
                          template_params=template_params)
        else:
            _provider(channel).send(recipient, subject, body)
    except NotConnected as exc:
        _record(business, order, audience, channel, recipient, subject, body, R.NOT_CONNECTED, str(exc))
    except Exception as exc:  # a mail server being down must never break an order
        log.warning("Could not send %s message: %s", channel, exc)
        _record(business, order, audience, channel, recipient, subject, body, R.FAILED, str(exc))
    else:
        _record(business, order, audience, channel, recipient, subject, body, R.SENT)


def absolute(request, path):
    if request is not None:
        return request.build_absolute_uri(path)
    return (settings.SITE_URL.rstrip("/") + path) if settings.SITE_URL else path


def tracking_path(order):
    return reverse("storefront:order_detail", args=[order.business.slug, order.token])


# ---------------------------------------------------------------- the two audiences


def order_details(order):
    """The items, total and delivery choice as plain lines for a chat message."""
    lines = []
    for item in order.active_items:
        extra = f" ({item.detail})" if item.detail else ""
        price = f" - PHP {item.shown_total:,.2f}" if item.shown_total is not None else ""
        lines.append(f"{item.qty} x {item.name}{extra}{price}")
    if order.grand_total is not None and all(i.price_shown for i in order.active_items):
        lines.append(f"Total: PHP {order.grand_total:,.2f}")
    lines.append(order.delivery_label)
    return "\n".join(lines)


def linked(contact, request=None):
    """Someone just connected their Messenger: answer at once with what they asked for."""
    business, order = contact.business, contact.order
    if order is None:
        body = f"You are connected. New orders for {business.name} will be sent here."
    else:
        if order.customer_id and not order.customer.pref_order_messenger:
            return
        body = (f"You are connected. We will send updates for your order {order.reference} here.\n\n"
                f"Status: {order.get_status_display()}\n\n{order_details(order)}\n\n"
                f"Track your order: {absolute(request, tracking_path(order))}")
    _send(business, order, contact.audience, contact.channel, "Messenger chat", "Connected", body)


def to_owner(order_or_business, title, body, path="", request=None, order=None):
    """Tell the owner: the Notifications page always, then the extra channels they switched on."""
    business = getattr(order_or_business, "business", order_or_business)
    OwnerNotification.objects.create(business=business, title=title[:140], body=body[:300], link=path)
    s = OrderSettings.for_business(business)
    text = f"{body}\n\nOpen in ShelfFolio: {absolute(request, path)}" if path else body
    subject = f"[{business.name}] {title}"
    if s.notify_email and s.notify_email_to:
        _send(business, order, "owner", "email", s.notify_email_to, subject, text)
    if s.notify_sms and s.notify_sms_to:
        _send(business, order, "owner", "sms", s.notify_sms_to, subject, f"{title}. {body}")
    if channels.meta_configured() and s.notify_messenger and s.messenger_handle:
        params = [order.reference, title, absolute(request, path)] if order else None
        _send(business, order, "owner", "messenger", s.messenger_handle, subject, text, params)


def to_shopper(order, title, body, request=None, headline=""):
    """Tell the shopper: bell if they have an account, then the ways they picked at checkout.

    Their tracking link always works, whatever they picked.
    """
    path = tracking_path(order)
    if order.customer_id:
        Notification.objects.create(customer=order.customer, title=title[:140], body=body[:300], link=path)
    chosen = {c for c in order.notify_via.split(",") if c}
    customer = order.customer if order.customer_id else None
    if customer:
        # The shopper's Settings > Preferences decide which ways we may use. They win over the
        # boxes ticked at checkout, and they apply to orders already placed, immediately.
        chosen = {c for c in chosen if getattr(customer, f"pref_order_{c}", True)}
    link = absolute(request, path)
    if order.is_pickup:
        from .models import OrderSettings

        where = OrderSettings.for_business(order.business).pickup_text
        if where:
            body = f"{body}\n\n{where}"
    text = f"{body}\n\nTrack your order {order.reference}: {link}"
    subject = f"[{order.business.name}] {title}"
    # A changed email or number takes effect at once, also for orders placed before the change.
    email = credentials.current_contact(customer, order.email, "email")
    phone = credentials.current_contact(customer, order.phone, "phone")
    if "email" in chosen and email:
        _send(order.business, order, "shopper", "email", email, subject, text)
    if "sms" in chosen and phone:
        _send(order.business, order, "shopper", "sms", phone, subject, f"{title}. {body} {link}")
    if channels.meta_configured() and "messenger" in chosen:
        params = [order.reference, headline or order.get_status_display(), link]
        _send(order.business, order, "shopper", "messenger", order.messenger or "Messenger chat", subject, text, params)


# ---------------------------------------------------------------- order events


def _owner_path(order):
    return reverse("owner:order_detail", args=[order.pk])


def order_placed(order, request=None):
    n = len(order.active_items)
    to_owner(order, f"New order {order.reference}", f"{order.name} ordered {n} item{'s' if n != 1 else ''} ({order.get_fulfilment_display().lower()}).", _owner_path(order), request, order)
    to_shopper(order, "We got your order", f"Thank you, {order.name}. Your order {order.reference} was received and is In Progress.", request)


def status_changed(order, request=None):
    to_shopper(order, f"Order {order.reference}: {order.get_status_display()}", f"Your order is now {order.get_status_display()}.", request)


def confirmation_requested(order, request=None):
    added = ", ".join(f"{i.qty} x {i.name}" for i in order.added_items)
    extra = f" The store added: {added}." if added else ""
    to_shopper(order, f"Please confirm order {order.reference}", f"Your items are ready.{extra} Please open your order and confirm it.", request,
               headline="Please confirm your order")


def shopper_decided(order, accepted, reason="", request=None):
    if accepted:
        to_owner(order, f"Order {order.reference} confirmed", f"{order.name} confirmed the prepared order. You can set it to Packed.", _owner_path(order), request, order)
    else:
        to_owner(order, f"Order {order.reference} declined", f"{order.name} declined: {reason}", _owner_path(order), request, order)


def shopper_added(order, what, request=None):
    to_owner(order, f"Order {order.reference} updated", f"{order.name} added: {what}", _owner_path(order), request, order)


def shopper_cancelled(order, reason="", request=None):
    to_owner(order, f"Order {order.reference} cancelled", f"{order.name} cancelled the order." + (f" Reason: {reason}" if reason else ""), _owner_path(order), request, order)


def owner_message(order, text, request=None):
    to_shopper(order, f"Message about order {order.reference}", text, request, headline="New message from the store")


def contact_received(msg, request=None):
    who = msg.name + (f" ({msg.phone})" if msg.phone else "")
    about = f" about {msg.product_name}" if msg.product_name else ""
    to_owner(msg.business, f"New message{about}", f"{who}: {msg.message}", reverse("owner:messages"), request)
