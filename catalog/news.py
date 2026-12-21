"""Store news and promotions: the one place that sends them, so the shopper's preference is respected.

"Promotions and new-product news" (Settings > Preferences) controls this. A shopper who switched
it off is skipped, always. Order updates and security messages are separate and never come here.
"""

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.urls import reverse

log = logging.getLogger(__name__)


def audience(business):
    """Active shoppers of this store who want news and have an email."""
    return business.customers.filter(is_active=True, pref_news=True).exclude(email="")


def send_store_news(business, subject, message, request=None):
    """Email the news to everyone who wants it. Returns (sent, failed). One bad address never stops the rest."""
    base = settings.SITE_URL.rstrip("/") if settings.SITE_URL else ""
    prefs = reverse("storefront:customer_preferences", args=[business.slug])
    link = base + prefs if base else (request.build_absolute_uri(prefs) if request is not None else prefs)
    sent = failed = 0
    for customer in audience(business):
        body = (
            f"Hello {customer.full_name.split()[0] if customer.full_name else 'there'},\n\n{message.strip()}\n\n"
            f"{business.name}\n\n--\nYou get this because news and promotions are switched on for your account. "
            f"Switch them off any time: {link}"
        )
        try:
            send_mail(f"[{business.name}] {subject}", body, settings.DEFAULT_FROM_EMAIL, [customer.email])
            sent += 1
        except Exception as exc:  # noqa: BLE001
            log.warning("News email to %s failed: %s", customer.email, exc)
            failed += 1
    return sent, failed
