"""Changing a shopper's username, email, contact number and password, safely.

Everything that proves "it is really you" lives here: short-lived single-use codes (stored only as
a keyed hash, limited tries, rate limited), the credential-change history, and the messages that
tell people what changed. Views stay thin and only call these functions.

Codes and security messages are ALWAYS sent. They ignore the shopper's notification preferences.
Texts (only the 'your new number' notice) go through the same Semaphore layer as order alerts (orders/channels.py). If texting is not
connected nothing is pretended: in development (DEBUG) the code is printed in the server window,
anywhere else the shopper is told texts are not available right now.
"""

import hashlib
import hmac
import logging
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from .models import CredentialChange, Customer, VerificationCode

log = logging.getLogger(__name__)
K, P = CredentialChange.Kind, VerificationCode.Purpose

CODE_TTL = timedelta(minutes=10)  # a code stops working after this
VERIFIED_WINDOW = timedelta(minutes=15)  # after a right code, this long to type the new value
MAX_ATTEMPTS = 5  # wrong tries before a code is dead
RESEND_AFTER = timedelta(seconds=60)  # one new code per minute...
SEND_LIMIT, SEND_WINDOW = 3, timedelta(minutes=15)  # ...and three per 15 minutes
PASSWORD_TRIES, PASSWORD_WINDOW = 5, 15 * 60  # wrong "current password" tries per 15 minutes
KEEP_OLD_PASSWORDS = 5  # remembered only as hashes, to recognise "your password was changed"


# ----------------------------------------------------------------------------- small helpers


def mask_email(email):
    name, _, domain = (email or "").partition("@")
    return f"{name[:2]}{'*' * max(len(name) - 2, 1)}@{domain}"


def mask_phone(phone):
    digits = re.sub(r"\D", "", phone or "")
    return f"{'*' * max(len(digits) - 3, 0)}{digits[-3:]}" if digits else ""


def ago(when, now=None):
    """'today', '1 day ago', '5 days ago' for the login hints."""
    days = ((now or timezone.now()) - when).days
    if days <= 0:
        return "today"
    return "1 day ago" if days == 1 else f"{days} days ago"


def _hash_code(customer, purpose, code):
    key = settings.SECRET_KEY.encode()
    return hmac.new(key, f"{customer.pk}:{purpose}:{code}".encode(), hashlib.sha256).hexdigest()


# ----------------------------------------------------------------------------- delivery


class Result:
    """What happened when we tried to send something."""

    def __init__(self, ok, message="", dev=False):
        self.ok, self.message, self.dev = ok, message, dev

    def __bool__(self):
        return self.ok


def send_sms(phone, text):
    """Real SMS through the existing messaging layer. Returns Result(ok, message, dev).

    dev=True means texting is not connected and we are in DEBUG, so the text was only printed in
    the server window (never claimed as sent to a phone)."""
    from orders import channels

    try:
        channels.provider_for("sms").send(phone, "", text)
    except channels.NotConnected as exc:
        if settings.DEBUG:
            log.warning("[DEV ONLY, texting is not connected] SMS to %s: %s", phone, text)
            print(f"\n=== DEV ONLY: texting is not connected, so this was NOT sent ===\nTo {phone}: {text}\n", flush=True)
            return Result(True, str(exc), dev=True)
        return Result(False, "Text messages are not available right now.")
    except Exception as exc:  # noqa: BLE001 - a provider problem must not crash the page
        log.warning("SMS to %s failed: %s", phone, exc)
        return Result(False, "We could not send the text message. Please try again in a moment.")
    return Result(True)


def send_email(address, subject, body):
    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [address], fail_silently=False)
    except Exception as exc:  # noqa: BLE001
        log.warning("Email to %s failed: %s", address, exc)
        return Result(False, "We could not send the email. Please try again in a moment.")
    return Result(True)


# ----------------------------------------------------------------------------- codes


def issue_code(customer, purpose):
    """Make and send a code by email, always to the shopper's CURRENT email address.

    Returns Result. ok=False carries a message that is safe to show.
    """
    now = timezone.now()
    recent = customer.verification_codes.filter(purpose=purpose, created_at__gte=now - SEND_WINDOW)
    latest = recent.first()
    if latest and now - latest.created_at < RESEND_AFTER:
        wait = int((RESEND_AFTER - (now - latest.created_at)).total_seconds()) + 1
        return Result(False, f"A code was just sent. You can ask for a new one in {wait} seconds.")
    if recent.count() >= SEND_LIMIT:
        return Result(False, "Too many codes were asked for. Please wait about 15 minutes and try again.")

    destination = customer.email
    if not destination:
        return Result(False, "There is no email on your account.")

    code = f"{secrets.randbelow(10**6):06d}"
    shop = customer.business.name
    sent = send_email(
        destination,
        f"[{shop}] Your verification code: {code}",
        f"Your verification code is {code}\n\nIt works once and expires in 10 minutes. "
        f"If you did not ask for it, you can ignore this message; nothing was changed.\n\n{shop}",
    )
    if not sent:
        return sent
    with transaction.atomic():
        customer.verification_codes.filter(purpose=purpose, used_at__isnull=True).update(used_at=now)  # old codes die
        VerificationCode.objects.create(
            customer=customer, purpose=purpose, sent_to=destination, code_hash=_hash_code(customer, purpose, code),
            expires_at=now + CODE_TTL,
        )
    return Result(True, f"We emailed a 6-digit code to your current email {mask_email(destination)}. It expires in 10 minutes.")


def live_code(customer, purpose):
    """The code a shopper can still type right now (not used, not expired, tries left), or None."""
    return customer.verification_codes.filter(
        purpose=purpose, used_at__isnull=True, verified_at__isnull=True,
        expires_at__gt=timezone.now(), attempts__lt=MAX_ATTEMPTS,
    ).first()


def check_code(customer, purpose, typed):
    """True when the typed code is right. Wrong tries are counted; after MAX_ATTEMPTS the code is dead."""
    typed = re.sub(r"\D", "", typed or "")
    with transaction.atomic():
        row = (
            customer.verification_codes.select_for_update()
            .filter(purpose=purpose, used_at__isnull=True, verified_at__isnull=True, expires_at__gt=timezone.now())
            .first()
        )
        if row is None or row.attempts >= MAX_ATTEMPTS:
            return Result(False, "That code has expired or was used up. Please ask for a new one.")
        row.attempts += 1
        if len(typed) == 6 and hmac.compare_digest(row.code_hash, _hash_code(customer, purpose, typed)):
            row.verified_at = timezone.now()
            row.save(update_fields=["attempts", "verified_at"])
            return Result(True)
        row.save(update_fields=["attempts"])
        left = MAX_ATTEMPTS - row.attempts
        if left <= 0:
            return Result(False, "That code is not right and has been cancelled. Please ask for a new one.")
        return Result(False, f"That code is not right. {left} {'try' if left == 1 else 'tries'} left.")


def verified_code(customer, purpose):
    """A code that was typed correctly a moment ago and not used yet: it unlocks the next step."""
    return customer.verification_codes.filter(
        purpose=purpose, used_at__isnull=True, verified_at__gt=timezone.now() - VERIFIED_WINDOW
    ).first()


def use_code(row):
    row.used_at = timezone.now()
    row.save(update_fields=["used_at"])


# ----------------------------------------------------------------------------- current password gate


def _gate_key(customer):
    return f"pwgate:{customer.pk}"


def check_current_password(customer, typed):
    """Result for the 'type your current password first' steps (limited tries, then a pause)."""
    key = _gate_key(customer)
    if cache.get(key, 0) >= PASSWORD_TRIES:
        return Result(False, "Too many wrong passwords. Please wait about 15 minutes, or use Forgot password.")
    if customer.has_password and customer.check_password(typed or ""):
        cache.delete(key)
        return Result(True)
    cache.add(key, 0, PASSWORD_WINDOW)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, PASSWORD_WINDOW)
    return Result(False, "That is not your current password.")


# ----------------------------------------------------------------------------- applying changes


def _record(customer, kind, old_value="", old_hash=""):
    CredentialChange.objects.create(customer=customer, kind=kind, old_value=old_value, old_password_hash=old_hash)


def _notify_shopper_security(customer, subject, body):
    """Security messages are never switched off by preferences."""
    if customer.email:
        send_email(customer.email, f"[{customer.business.name}] {subject}", body)


@transaction.atomic
def change_username(customer, new):
    old = customer.username or ""
    _record(customer, K.USERNAME, old)
    customer.username = new
    customer.save(update_fields=["username"])
    _notify_shopper_security(
        customer, "Your username was changed",
        f"Hello {customer.full_name},\n\nYour username for {customer.business.name} was just changed. "
        "Use the new one to log in.\n\nIf this was not you, reset your password right away "
        "with 'Forgot password' on the login page.",
    )


def change_email(customer, new):
    """Switch the email, then tell the NEW address (as asked) and the old one (as a safety net)."""
    old = customer.email
    with transaction.atomic():
        _record(customer, K.EMAIL, old)
        customer.email = new
        customer.save(update_fields=["email"])
    shop = customer.business.name
    told_new = send_email(
        new, f"[{shop}] This is now your email address",
        f"Hello {customer.full_name},\n\nThis email address is now the email address of your {shop} account. "
        "You will use it to log in and we will send your order updates and codes here.\n\n"
        "If you did not do this, please reset your password and contact the store.",
    )
    if old and old != new:
        send_email(
            old, f"[{shop}] Your email address was changed",
            f"Hello {customer.full_name},\n\nThe email address of your {shop} account was changed, "
            "so this address no longer receives messages about it. If this was not you, contact the store right away.",
        )
    return told_new


def change_phone(customer, new):
    """Switch the contact number, then text the NEW number (as asked) and email the shopper."""
    old = customer.phone
    with transaction.atomic():
        _record(customer, K.PHONE, old)
        customer.phone = new
        customer.save(update_fields=["phone"])
    shop = customer.business.name
    told_new = send_sms(new, f"{shop}: this number is now the contact number of your account. If this was not you, contact the store.")
    _notify_shopper_security(
        customer, "Your contact number was changed",
        f"Hello {customer.full_name},\n\nThe contact number of your {shop} account was changed. "
        "If this was not you, reset your password and contact the store.",
    )
    return told_new


@transaction.atomic
def change_password(customer, raw):
    _record(customer, K.PASSWORD, old_hash=customer.password if customer.has_password else "")
    customer.set_password(raw)
    customer.save(update_fields=["password"])
    old = customer.credential_changes.filter(kind=K.PASSWORD).exclude(old_password_hash="")
    for stale in old[KEEP_OLD_PASSWORDS:]:  # keep only the newest few hashes
        CredentialChange.objects.filter(pk=stale.pk).update(old_password_hash="")
    _notify_shopper_security(
        customer, "Your password was changed",
        f"Hello {customer.full_name},\n\nThe password of your {customer.business.name} account was just changed. "
        "If this was not you, use 'Forgot password' on the login page to set a new one.",
    )


# ----------------------------------------------------------------------------- finding people


def find_customer(business, identifier):
    """The shopper of this store whose CURRENT email or username is `identifier`, or None."""
    identifier = (identifier or "").strip().lower()
    if not identifier:
        return None
    field = "email" if "@" in identifier else "username"
    return Customer.objects.filter(business=business, **{field: identifier}).first()


def current_contact(customer, stored, kind):
    """The address / number to use NOW for a value saved earlier on an order.

    If the order still holds the shopper's old email (or number) it is swapped for the new one, so
    a change takes effect for messages about orders already placed. A different address typed on
    purpose at checkout (for example a gift for someone else) is left alone.
    """
    if not customer:
        return stored
    current = customer.email if kind == K.EMAIL else customer.phone
    stored_norm = (stored or "").strip().lower()
    if not stored_norm or stored_norm == (current or "").strip().lower():
        return current or stored
    olds = {c.old_value.strip().lower() for c in customer.credential_changes.filter(kind=kind)}
    return current if stored_norm in olds and current else stored


# ----------------------------------------------------------------------------- old login hints


def explain_old_login(business, identifier, password):
    """Why a login failed, when the person clearly knows an OLD credential. Else None.

    A hint is only given when the typed password really belongs to the account (its current
    password or one it used to have). So it can never be used to find out whether somebody
    else's username or email exists: you only learn something if you already know the account.
    The new username / email is never revealed.
    """
    ident = (identifier or "").strip().lower()
    if not ident or not password:
        return None
    is_email = "@" in ident
    kind = K.EMAIL if is_email else K.USERNAME
    word = "email" if is_email else "username"
    now = timezone.now()

    current = find_customer(business, ident)
    if current is not None:
        # Right username/email, so the only thing that can be old is the password.
        when = _old_password_changed_at(current, password)
        if when and not current.check_password(password):
            return f"Your password was changed {ago(when, now)}. Please log in with your new password."
        return None

    change = (
        CredentialChange.objects.filter(customer__business=business, kind=kind, old_value__iexact=ident)
        .select_related("customer").first()
    )
    if change is None:
        return None
    customer = change.customer
    if customer.check_password(password):
        return f"This {word} was changed {ago(change.created_at, now)}. Please use your new {word} to log in."
    when = _old_password_changed_at(customer, password)
    if when:
        return (
            f"Your {word} was changed {ago(change.created_at, now)} and your password was changed "
            f"{ago(when, now)}. Please log in with your new {word} and new password."
        )
    return None


def _old_password_changed_at(customer, typed):
    for change in customer.credential_changes.filter(kind=K.PASSWORD).exclude(old_password_hash=""):
        if check_password(typed, change.old_password_hash):
            return change.created_at
    return None
