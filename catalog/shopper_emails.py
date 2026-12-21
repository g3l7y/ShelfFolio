"""The welcome email sent to a new shopper (email sign-up and Google sign-up)."""

import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.urls import reverse
from django.utils.html import escape

log = logging.getLogger(__name__)


def _store_url(request, business):
    path = reverse("storefront:home", args=[business.slug])
    base = settings.SITE_URL.rstrip("/") if settings.SITE_URL else ""
    if base:
        return base + path
    return request.build_absolute_uri(path) if request is not None else path


def send_welcome_email(request, customer):
    """Send the welcome message once. A mail problem must never stop someone from signing up."""
    if customer.welcome_sent or not customer.email:
        return False
    business = customer.business
    shop = business.name
    first = customer.full_name.split()[0] if customer.full_name else "there"
    url = _store_url(request, business)
    text = (
        f"Hello {first},\n\n"
        f"Welcome to {shop}! Thank you for creating an account with us. We are glad to have you.\n\n"
        "With your account you can:\n"
        "  - check out faster with your saved address and contact details\n"
        "  - see all your orders and their status in one place\n"
        "  - save items to your wishlist\n"
        "  - get updates about your orders\n\n"
        f"Start browsing: {url}\n\n"
        f"Your username is: {customer.username}\n\n"
        "If you have any questions, just reply to this email and we will be happy to help.\n\n"
        f"Warm regards,\nThe {shop} Team\n"
    )
    html = (
        '<div style="font-family:Arial,Helvetica,sans-serif;max-width:560px;margin:auto;'
        'color:#2b2b2b;line-height:1.55">'
        f"<h2 style=\"margin-bottom:4px\">Welcome to {escape(shop)}!</h2>"
        f"<p>Hello {escape(first)},</p>"
        f"<p>Thank you for creating an account with us. We are glad to have you.</p>"
        "<p><strong>With your account you can:</strong></p><ul>"
        "<li>check out faster with your saved address and contact details</li>"
        "<li>see all your orders and their status in one place</li>"
        "<li>save items to your wishlist</li>"
        "<li>get updates about your orders</li></ul>"
        f'<p><a href="{escape(url)}" style="background:#7a4b2a;color:#fff;padding:10px 18px;'
        'border-radius:6px;text-decoration:none;display:inline-block">Start browsing</a></p>'
        f"<p>Your username is <strong>{escape(customer.username or '')}</strong>.</p>"
        "<p>If you have any questions, just reply to this email and we will be happy to help.</p>"
        f"<p>Warm regards,<br>The {escape(shop)} Team</p></div>"
    )
    try:
        message = EmailMultiAlternatives(
            f"Welcome to {shop}",
            text,
            settings.DEFAULT_FROM_EMAIL,
            [customer.email],
            reply_to=[business.email] if business.email else None,
        )
        message.attach_alternative(html, "text/html")
        message.send()
    except Exception:  # noqa: BLE001 - never block sign-up because of email trouble
        log.exception("Could not send the welcome email to %s", customer.email)
        return False
    customer.welcome_sent = True
    customer.save(update_fields=["welcome_sent"])
    return True
