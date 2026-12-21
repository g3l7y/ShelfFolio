"""Real senders for text messages (Semaphore) and Messenger (Meta Graph API).

Each provider has `.send(recipient, subject, body)`. It raises `NotConnected` when keys are
missing or the person cannot be reached yet, and any other exception when the provider refused
the message. It returns normally only when the provider accepted the message. Nothing here
pretends: `orders.notify` records exactly what happened.

Secrets are read from settings (which read .env). They are never logged or stored.
"""

import logging
import re
from datetime import timedelta

import requests
from django.conf import settings
from django.utils import timezone

log = logging.getLogger(__name__)
TIMEOUT = 8  # seconds: an order must never hang because a provider is slow
META_WINDOW = timedelta(hours=24)  # Meta only allows free replies within 24h of the person's message


class NotConnected(Exception):
    """No account/keys yet, or this person cannot be reached automatically yet."""


class ProviderError(Exception):
    """The provider was reached but refused or failed to send."""


def _clean_error(text):
    """Keep provider errors short and make sure no key slips into the log."""
    for secret in (settings.SEMAPHORE_API_KEY, settings.META_PAGE_ACCESS_TOKEN, settings.META_APP_SECRET):
        if secret:
            text = text.replace(secret, "***")
    return text[:250]


class NoProvider:
    def send(self, recipient, subject, body, **_):
        raise NotConnected("No provider is connected for this channel yet.")


# ----------------------------------------------------------------------------- SMS


def normalize_ph_number(raw):
    """09171234567, +63 917 123 4567 and 9171234567 all become 639171234567. None if not a PH mobile."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("63") and len(digits) == 12:
        pass
    elif digits.startswith("09") and len(digits) == 11:
        digits = "63" + digits[1:]
    elif digits.startswith("9") and len(digits) == 10:
        digits = "63" + digits
    else:
        return None
    return digits


class SemaphoreSMS:
    """https://semaphore.co/docs : POST /api/v4/messages (Philippine numbers, paid credits)."""

    url = "https://api.semaphore.co/api/v4/messages"
    ok_statuses = {"pending", "queued", "sent"}

    def send(self, recipient, subject, body):
        if not settings.SEMAPHORE_API_KEY:
            raise NotConnected("SEMAPHORE_API_KEY is missing in .env.")
        number = normalize_ph_number(recipient)
        if not number:
            raise ProviderError("Not a Philippine mobile number (use 09xx xxx xxxx).")
        data = {"apikey": settings.SEMAPHORE_API_KEY, "number": number, "message": body}
        if settings.SEMAPHORE_SENDER_NAME:
            data["sendername"] = settings.SEMAPHORE_SENDER_NAME
        try:
            resp = requests.post(self.url, data=data, timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise ProviderError(_clean_error(f"Could not reach Semaphore: {exc}")) from None
        try:
            payload = resp.json()
        except ValueError:
            payload = None
        if resp.status_code == 200 and isinstance(payload, list) and payload:
            if str(payload[0].get("status", "")).lower() in self.ok_statuses:
                return
            raise ProviderError(_clean_error(f"Semaphore status: {payload[0].get('status')}"))
        raise ProviderError(_clean_error(f"Semaphore refused ({resp.status_code}): {payload or resp.text}"))


# ----------------------------------------------------------------------------- Meta


def graph_url(path):
    return f"https://graph.facebook.com/{settings.META_GRAPH_VERSION}/{path.lstrip('/')}"


def _template(params):
    # Meta rejects line breaks and # $ % inside template values
    values = [" ".join(re.sub(r"[#$%]", "", str(p)).split()) for p in params]
    return {
        "name": settings.META_UTILITY_TEMPLATE,
        "language": {"code": settings.META_UTILITY_LANGUAGE},
        "components": [{"type": "body", "parameters": [{"type": "text", "text": v} for v in values]}],
    }


class MetaMessaging:
    """Sends one text message through the Page to a Messenger PSID."""

    def __init__(self, channel):
        self.channel = channel

    def send(self, recipient, subject, body, last_inbound_at=None, template_params=None):
        if not settings.META_PAGE_ACCESS_TOKEN:
            raise NotConnected("META_PAGE_ACCESS_TOKEN is missing in .env.")
        if not recipient:
            raise NotConnected("Not linked yet: they must send the link message to your page once.")
        kind, message = "RESPONSE", {"text": body[:1900]}
        if last_inbound_at and timezone.now() - last_inbound_at > META_WINDOW:
            # Later than 24h Meta only takes a "utility message": a template it approved beforehand.
            if not (template_params and settings.META_UTILITY_TEMPLATE):
                raise NotConnected("Meta only allows a reply within 24 hours of their last message. Send it by hand.")
            kind, message = "UTILITY", {"template": _template(template_params)}
        try:
            resp = requests.post(
                graph_url(f"{settings.META_PAGE_ID or 'me'}/messages"),
                params={"access_token": settings.META_PAGE_ACCESS_TOKEN},
                json={"recipient": {"id": recipient}, "messaging_type": kind, "message": message},
                timeout=TIMEOUT,
            )
        except requests.RequestException as exc:
            raise ProviderError(_clean_error(f"Could not reach Meta: {exc}")) from None
        if resp.status_code == 200:
            return
        try:
            err = resp.json().get("error", {})
            text = f"Meta error {err.get('code')}: {err.get('message')}"
        except ValueError:
            text = f"Meta refused ({resp.status_code})"
        raise ProviderError(_clean_error(text))


PROVIDERS = {
    "sms": {"none": NoProvider(), "semaphore": SemaphoreSMS()},
    "messenger": {"none": NoProvider(), "meta": MetaMessaging("messenger")},
}


def provider_for(channel):
    if channel == "sms":
        name = settings.SMS_PROVIDER
    else:
        name = "meta" if settings.META_PAGE_ACCESS_TOKEN else "none"
    return PROVIDERS[channel].get(name, PROVIDERS[channel]["none"])


# ----------------------------------------------------------------------------- status


def status(channel):
    """(state, text) where state is 'connected', 'partial' or 'off'. Reads only real config."""
    if channel == "sms":
        if settings.SMS_PROVIDER == "semaphore" and settings.SEMAPHORE_API_KEY:
            return "connected", "Connected: Semaphore key found in .env. Texts are sent for real (each uses Semaphore credits)."
        if settings.SMS_PROVIDER == "semaphore":
            return "off", "Not connected: SMS_PROVIDER is semaphore but SEMAPHORE_API_KEY is empty."
        return "off", "Not connected: needs a Semaphore account (see docs/messaging-setup.md). Until then you get a tap-to-text link."
    nice = "Messenger"
    if not settings.META_PAGE_ACCESS_TOKEN:
        return "off", f"Not connected: needs a Meta app and page token (see docs/messaging-setup.md). Until then you get a tap-to-open {nice} link."
    if not (settings.META_APP_SECRET and settings.META_VERIFY_TOKEN):
        return "partial", f"Partly connected: token found, but the webhook keys (META_APP_SECRET, META_VERIFY_TOKEN) are missing, so {nice} people cannot be linked."
    return "connected", f"Connected: keys found in .env. You (and shoppers) link once by messaging your page; then {nice} alerts are sent for real."


def meta_configured():
    """Messenger automatic messages are optional and stay hidden until a Meta token is set."""
    return bool(settings.META_PAGE_ACCESS_TOKEN)


def email_status():
    """(state, text) for real email. Reads only the real settings; 'connected' means a password is set."""
    smtp = settings.EMAIL_BACKEND.endswith("smtp.EmailBackend")
    if smtp and settings.EMAIL_HOST and settings.EMAIL_HOST_USER and settings.EMAIL_HOST_PASSWORD:
        return "connected", f"Connected: emails are sent from {settings.EMAIL_HOST_USER} through {settings.EMAIL_HOST}. Use \"Send a test email\" to check it."
    if settings.EMAIL_HOST_USER and not settings.EMAIL_HOST_PASSWORD:
        return "partial", f"Not finished: {settings.EMAIL_HOST_USER} is set but the Gmail app password is missing in the .env file (EMAIL_HOST_PASSWORD). Until then emails only print in the server window and are NOT sent. Steps: docs/gmail-setup.md."
    return "off", "Not connected: emails are NOT sent. They only print in the server window. Set up Gmail in the .env file (docs/gmail-setup.md)."
