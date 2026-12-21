"""The welcome email sent to every new business owner (email sign-up and Google sign-in)."""

import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.urls import reverse

log = logging.getLogger(__name__)


def _dashboard_url(request):
    path = reverse("owner:dashboard")
    base = settings.SITE_URL.rstrip("/") if settings.SITE_URL else ""
    if base:
        return base + path
    return request.build_absolute_uri(path) if request is not None else path


def send_welcome_email(request, business):
    """Send the welcome message. A mail problem must never stop someone from signing up."""
    if not business.email:
        return False
    url = _dashboard_url(request)
    name = business.name
    text = (
        f"Welcome to ShelfFolio, {name}!\n\n"
        "We are delighted to have you with us. ShelfFolio gives your business its own online "
        "storefront: add your products and prices, share your store link with customers, and "
        "manage orders and messages from one simple dashboard.\n\n"
        "To get started:\n"
        "  1. Add your products (or import your price list).\n"
        "  2. Review how your storefront looks.\n"
        "  3. Publish it when you are ready.\n\n"
        "Optionally, add your Facebook @username in Social & contact links so "
        "shoppers get tap-to-chat buttons on your store.\n\n"
        f"Open your dashboard: {url}\n\n"
        "If you have any questions, simply reply to this email.\n\n"
        "Warm regards,\nThe ShelfFolio Team\n"
    )
    html = (
        '<div style="font-family:Arial,Helvetica,sans-serif;max-width:560px;margin:auto;'
        'color:#2b2b2b;line-height:1.55">'
        f"<h2 style=\"margin-bottom:4px\">Welcome to ShelfFolio, {_esc(name)}!</h2>"
        "<p>We are delighted to have you with us. ShelfFolio gives your business its own online "
        "storefront: add your products and prices, share your store link with customers, and "
        "manage orders and messages from one simple dashboard.</p>"
        "<p><strong>To get started</strong></p><ol>"
        "<li>Add your products (or import your price list).</li>"
        "<li>Review how your storefront looks.</li>"
        "<li>Publish it when you are ready.</li></ol>"
        "<p>Optionally, add your Facebook @username in Social &amp; contact links so "
        "shoppers get tap-to-chat buttons on your store.</p>"
        f'<p><a href="{_esc(url)}" style="background:#7a4b2a;color:#fff;padding:10px 18px;'
        'border-radius:6px;text-decoration:none;display:inline-block">Open your dashboard</a></p>'
        "<p>If you have any questions, simply reply to this email.</p>"
        "<p>Warm regards,<br>The ShelfFolio Team</p></div>"
    )
    try:
        message = EmailMultiAlternatives(
            "Welcome to ShelfFolio", text, settings.DEFAULT_FROM_EMAIL, [business.email]
        )
        message.attach_alternative(html, "text/html")
        message.send()
        return True
    except Exception:  # noqa: BLE001 - never block sign-up because of email trouble
        log.exception("Could not send the welcome email to %s", business.email)
        return False


def _esc(value):
    from django.utils.html import escape

    return escape(value)
