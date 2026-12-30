"""Notifications for orders, in one place.

Three things are always real:
  - the Notifications page of the owner (OwnerNotification),
  - the bell of a logged-in shopper (catalog.Notification),
  - email (Django's mail system: printed in the terminal while developing, SMTP in production).

Nothing is sent through social media: owners and shoppers reach each other with the links they
paste (Account Details), which just open the other person's profile. Every email attempt is written
to OutboundMessage as sent, failed or not connected, so nothing is ever reported as sent when it was not.
"""

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.urls import reverse

from catalog import credentials
from catalog.models import Notification

from .models import OrderSettings, OutboundMessage, OwnerNotification

log = logging.getLogger(__name__)

SHOPPER_CHANNELS = [
    ("email", "Email"),
]
R = OutboundMessage.Result


def _record(business, order, audience, channel, recipient, subject, body, result, detail=""):
    OutboundMessage.objects.create(
        business=business, order=order, audience=audience, channel=channel,
        recipient=recipient[:200], subject=subject[:200], body=body, result=result, detail=detail[:300],
    )


def _send(business, order, audience, channel, recipient, subject, body):
    if not recipient:
        return
    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [recipient], fail_silently=False)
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


def to_owner(order_or_business, title, body, path="", request=None, order=None):
    """Tell the owner: the Notifications page always, then the extra channels they switched on."""
    business = getattr(order_or_business, "business", order_or_business)
    OwnerNotification.objects.create(business=business, title=title[:140], body=body[:300], link=path)
    s = OrderSettings.for_business(business)
    text = f"{body}\n\nOpen in ShelfFolio: {absolute(request, path)}" if path else body
    subject = f"[{business.name}] {title}"
    if s.notify_email and s.notify_email_to:
        _send(business, order, "owner", "email", s.notify_email_to, subject, text)


def to_shopper(order, title, body, request=None):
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
    if "email" in chosen and email:
        _send(order.business, order, "shopper", "email", email, subject, text)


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
    to_shopper(order, f"Please confirm order {order.reference}", f"Your items are ready.{extra} Please open your order and confirm it.", request)


def shopper_decided(order, accepted, reason="", request=None):
    if accepted:
        to_owner(order, f"Order {order.reference} confirmed", f"{order.name} confirmed the prepared order. You can set it to Packed.", _owner_path(order), request, order)
    else:
        to_owner(order, f"Order {order.reference} declined", f"{order.name} declined: {reason}", _owner_path(order), request, order)


def shopper_received(order, ok, reason="", request=None):
    if ok:
        to_owner(order, f"Order {order.reference} received", f"{order.name} confirmed they received the order.", _owner_path(order), request, order)
    else:
        to_owner(order, f"Order {order.reference}: a problem", f"{order.name} reported a problem: {reason}", _owner_path(order), request, order)


def shopper_refund(order, got, request=None):
    if got:
        to_owner(order, f"Order {order.reference}: refund received", f"{order.name} confirmed they got the refund.", _owner_path(order), request, order)
    else:
        to_owner(order, f"Order {order.reference}: refund not received", f"{order.name} says the refund has not arrived yet.", _owner_path(order), request, order)


def shopper_extra_payment(order, request=None):
    to_owner(order, f"Order {order.reference}: how they pay for added items",
             f"{order.name} will pay for the added items by: {order.extra_payment_label}.", _owner_path(order), request, order)


def shopper_added(order, what, request=None):
    to_owner(order, f"Order {order.reference} updated", f"{order.name} added: {what}", _owner_path(order), request, order)


def shopper_cancelled(order, reason="", request=None):
    to_owner(order, f"Order {order.reference} cancelled", f"{order.name} cancelled the order." + (f" Reason: {reason}" if reason else ""), _owner_path(order), request, order)


def owner_message(order, text, request=None):
    to_shopper(order, f"Message about order {order.reference}", text, request)


def contact_received(msg, request=None):
    who = msg.name + (f" ({msg.phone})" if msg.phone else "")
    about = f" about {msg.product_name}" if msg.product_name else ""
    to_owner(msg.business, f"New message{about}", f"{who}: {msg.message}", reverse("owner:messages"), request)
