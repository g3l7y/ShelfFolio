"""Changing a business owner's business name, email, contact number and password, safely.

This is the OWNER's own copy of the shopper rules in `catalog/credentials.py`. It uses its own
tables (accounts.OwnerCredentialChange / OwnerVerificationCode) and only ever touches the owner's
Django user and Business, never a shopper `Customer`, so owner and shopper accounts cannot mix.

The business name is the owner's "username": it is what they type to log in, so changing it asks
for the current password first. Everything else follows the shopper rules: short-lived single-use
codes stored only as a keyed hash, limited tries, rate limited, a change history, and a login hint
for people who still use an old credential. Codes and security messages are always sent.
"""

import hashlib
import hmac
import logging
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from catalog.credentials import Result, ago, mask_email, mask_phone, send_email  # plain helpers, no shopper data
from catalog.models import Business

from .models import OwnerCredentialChange, OwnerVerificationCode

log = logging.getLogger(__name__)
K, P = OwnerCredentialChange.Kind, OwnerVerificationCode.Purpose

CODE_TTL = timedelta(minutes=10)  # a code stops working after this
VERIFIED_WINDOW = timedelta(minutes=15)  # after a right code, this long to type the new value
MAX_ATTEMPTS = 5  # wrong tries before a code is dead
RESEND_AFTER = timedelta(seconds=60)  # one new code per minute...
SEND_LIMIT, SEND_WINDOW = 3, timedelta(minutes=15)  # ...and three per 15 minutes
PASSWORD_TRIES, PASSWORD_WINDOW = 5, 15 * 60  # wrong "current password" tries per 15 minutes
KEEP_OLD_PASSWORDS = 5  # remembered only as hashes

__all__ = ["mask_email", "mask_phone"]


def current_email(business):
    """Where codes and security messages go: the business email, else the login's email."""
    owner = business.owner
    return business.email or (owner.email if owner else "")


def _hash_code(business, purpose, code):
    key = settings.SECRET_KEY.encode()
    return hmac.new(key, f"owner:{business.pk}:{purpose}:{code}".encode(), hashlib.sha256).hexdigest()


# ----------------------------------------------------------------------------- codes


def issue_code(business, purpose):
    """Make a code and email it to the owner's CURRENT email. Returns a Result safe to show."""
    now = timezone.now()
    recent = business.verification_codes.filter(purpose=purpose, created_at__gte=now - SEND_WINDOW)
    latest = recent.first()
    if latest and now - latest.created_at < RESEND_AFTER:
        wait = int((RESEND_AFTER - (now - latest.created_at)).total_seconds()) + 1
        return Result(False, f"A code was just sent. You can ask for a new one in {wait} seconds.")
    if recent.count() >= SEND_LIMIT:
        return Result(False, "Too many codes were asked for. Please wait about 15 minutes and try again.")

    destination = current_email(business)
    if not destination:
        return Result(False, "There is no email on your account.")

    code = f"{secrets.randbelow(10**6):06d}"
    sent = send_email(
        destination,
        f"[ShelfFolio] Your verification code: {code}",
        f"Your ShelfFolio verification code for {business.name} is {code}\n\n"
        "It works once and expires in 10 minutes. If you did not ask for it, you can ignore this "
        "message; nothing was changed.\n\nShelfFolio",
    )
    if not sent:
        return sent
    with transaction.atomic():
        business.verification_codes.filter(purpose=purpose, used_at__isnull=True).update(used_at=now)  # old codes die
        OwnerVerificationCode.objects.create(
            business=business, purpose=purpose, sent_to=destination,
            code_hash=_hash_code(business, purpose, code), expires_at=now + CODE_TTL,
        )
    return Result(True, f"We emailed a 6-digit code to your current email {mask_email(destination)}. It expires in 10 minutes.")


def live_code(business, purpose):
    """The code the owner can still type right now (not used, not expired, tries left), or None."""
    return business.verification_codes.filter(
        purpose=purpose, used_at__isnull=True, verified_at__isnull=True,
        expires_at__gt=timezone.now(), attempts__lt=MAX_ATTEMPTS,
    ).first()


def check_code(business, purpose, typed):
    """Result(True) when the typed code is right. Wrong tries are counted; after MAX_ATTEMPTS it is dead."""
    typed = re.sub(r"\D", "", typed or "")
    with transaction.atomic():
        row = (
            business.verification_codes.select_for_update()
            .filter(purpose=purpose, used_at__isnull=True, verified_at__isnull=True, expires_at__gt=timezone.now())
            .first()
        )
        if row is None or row.attempts >= MAX_ATTEMPTS:
            return Result(False, "That code has expired or was used up. Please ask for a new one.")
        row.attempts += 1
        if len(typed) == 6 and hmac.compare_digest(row.code_hash, _hash_code(business, purpose, typed)):
            row.verified_at = timezone.now()
            row.save(update_fields=["attempts", "verified_at"])
            return Result(True)
        row.save(update_fields=["attempts"])
        left = MAX_ATTEMPTS - row.attempts
        if left <= 0:
            return Result(False, "That code is not right and has been cancelled. Please ask for a new one.")
        return Result(False, f"That code is not right. {left} {'try' if left == 1 else 'tries'} left.")


def verified_code(business, purpose):
    """A code typed correctly a moment ago and not used yet: it unlocks the next step."""
    return business.verification_codes.filter(
        purpose=purpose, used_at__isnull=True, verified_at__gt=timezone.now() - VERIFIED_WINDOW
    ).first()


def use_code(row):
    row.used_at = timezone.now()
    row.save(update_fields=["used_at"])


# ----------------------------------------------------------------------------- current password gate


def check_current_password(business, typed):
    """Result for the 'type your current password first' steps (limited tries, then a pause)."""
    key = f"owner-pwgate:{business.pk}"
    if cache.get(key, 0) >= PASSWORD_TRIES:
        return Result(False, "Too many wrong passwords. Please wait about 15 minutes, or use Forgot password.")
    owner = business.owner
    if owner is not None and owner.has_usable_password() and owner.check_password(typed or ""):
        cache.delete(key)
        return Result(True)
    cache.add(key, 0, PASSWORD_WINDOW)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, PASSWORD_WINDOW)
    return Result(False, "That is not your current password.")


# ----------------------------------------------------------------------------- applying changes


def _record(business, kind, old_value="", old_hash=""):
    OwnerCredentialChange.objects.create(business=business, kind=kind, old_value=old_value, old_password_hash=old_hash)


def _tell_owner(business, subject, body):
    """Security messages are always sent to the owner's email."""
    to = current_email(business)
    if to:
        send_email(to, f"[ShelfFolio] {subject}", body)


@transaction.atomic
def change_business_name(business, new):
    """The business name is the owner's username. The storefront link (slug) is NOT changed, so
    links already shared with shoppers keep working."""
    old = business.name
    _record(business, K.BUSINESS_NAME, old)
    business.name = new
    business.save(update_fields=["name"])
    owner = business.owner
    if owner is not None and (owner.username or "").lower() == old.lower():
        owner.username = new  # an older account whose login name WAS the business name: the old name stops working
        owner.save(update_fields=["username"])
    _tell_owner(
        business, "Your business name was changed",
        f"Hello,\n\nThe business name of your ShelfFolio account was just changed from {old} to {new}. "
        "Use the new name to log in.\n\nIf this was not you, change your password right away.",
    )


def change_email(business, new):
    """Switch the email, then tell the NEW address (as asked) and the old one (as a safety net)."""
    old = current_email(business)
    owner = business.owner
    with transaction.atomic():
        _record(business, K.EMAIL, old)
        business.email = new
        business.save(update_fields=["email"])
        if owner is not None:
            owner.email = new
            fields = ["email"]
            if (owner.username or "").lower() == (old or "").lower():
                owner.username = new  # the login name WAS the email, so the old email stops working
                fields.append("username")
            owner.save(update_fields=fields)
    told_new = send_email(
        new, "[ShelfFolio] This is now your email address",
        f"Hello,\n\nThis email address is now the email address of your ShelfFolio account for {business.name}. "
        "Log in with it, and we will send your codes and order alerts here.\n\n"
        "If you did not do this, please contact ShelfFolio right away.",
    )
    if old and old.lower() != new.lower():
        send_email(
            old, "[ShelfFolio] Your email address was changed",
            f"Hello,\n\nThe email address of your ShelfFolio account for {business.name} was changed, "
            "so this address no longer receives messages about it. If this was not you, contact ShelfFolio right away.",
        )
    return told_new


def _text_new_number(phone, text):
    """Text the new number when SMS is connected. Returns True if sent, False when it is not available."""
    from orders import channels

    try:
        channels.provider_for("sms").send(phone, "", text)
    except channels.NotConnected:
        return False
    except Exception as exc:  # noqa: BLE001 - a provider problem must not break the change
        log.warning("SMS to %s failed: %s", phone, exc)
        return False
    return True


def change_phone(business, new):
    """Switch the contact number, then tell the NEW number by text if texting is available,
    otherwise by email. Returns "sms" or "email" (or "" when neither could be sent)."""
    old = business.contact_number
    with transaction.atomic():
        _record(business, K.PHONE, old)
        business.contact_number = new
        business.save(update_fields=["contact_number"])
    note = f"ShelfFolio: this number is now the contact number of your account for {business.name}. If this was not you, contact ShelfFolio."
    if _text_new_number(new, note):
        way = "sms"
    else:
        to = current_email(business)
        way = "email" if to and send_email(
            to, "[ShelfFolio] Your contact number was changed",
            f"Hello,\n\nThe contact number of your ShelfFolio account for {business.name} is now {new}. "
            "We could not text the new number, so we are telling you here instead.\n\n"
            "If this was not you, change your password and contact ShelfFolio.",
        ) else ""
    if way == "sms":
        _tell_owner(
            business, "Your contact number was changed",
            f"Hello,\n\nThe contact number of your ShelfFolio account for {business.name} was changed. "
            "If this was not you, change your password and contact ShelfFolio.",
        )
    return way


@transaction.atomic
def change_password(business, raw):
    owner = business.owner
    _record(business, K.PASSWORD, old_hash=owner.password if owner.has_usable_password() else "")
    owner.set_password(raw)
    owner.save(update_fields=["password"])
    old = business.credential_changes.filter(kind=K.PASSWORD).exclude(old_password_hash="")
    for stale in old[KEEP_OLD_PASSWORDS:]:  # keep only the newest few hashes
        OwnerCredentialChange.objects.filter(pk=stale.pk).update(old_password_hash="")
    _tell_owner(
        business, "Your password was changed",
        f"Hello,\n\nThe password of your ShelfFolio account for {business.name} was just changed. "
        "If this was not you, use 'Forgot password' in Account Credentials to set a new one.",
    )


# ----------------------------------------------------------------------------- old login hints


def find_business(ident):
    """The business whose CURRENT business name, email or login name is `ident`, or None."""
    User = get_user_model()
    biz = Business.objects.filter(name__iexact=ident, owner__isnull=False).select_related("owner").first()
    if biz is None:
        user = User.objects.filter(email__iexact=ident).first() or User.objects.filter(username__iexact=ident).first()
        biz = Business.objects.filter(owner=user).select_related("owner").first() if user else None
    if biz is None:
        biz = Business.objects.filter(email__iexact=ident, owner__isnull=False).select_related("owner").first()
    return biz


def _old_password_changed_at(business, typed):
    for change in business.credential_changes.filter(kind=K.PASSWORD).exclude(old_password_hash=""):
        if check_password(typed, change.old_password_hash):
            return change.created_at
    return None


def explain_old_login(identifier, password):
    """Why an owner login failed, when the person clearly knows an OLD credential. Else None.

    A hint is only given when the typed password really belongs to the account (its current
    password or one it used to have). So it cannot be used to find out whether somebody else's
    business name or email exists: you only learn something if you already know the account.
    The new business name / email is never revealed.
    """
    ident = " ".join((identifier or "").split())
    if not ident or not password:
        return None
    now = timezone.now()

    current = find_business(ident)
    if current is not None:
        # Right name/email, so the only thing that can be old is the password.
        owner = current.owner
        when = _old_password_changed_at(current, password)
        if when and not owner.check_password(password):
            return f"Your password was changed {ago(when, now)}. Please log in with your new password."
        return None

    is_email = "@" in ident
    kinds = [K.EMAIL] if is_email else [K.BUSINESS_NAME]
    change = (
        OwnerCredentialChange.objects.filter(kind__in=kinds, old_value__iexact=ident)
        .select_related("business__owner").first()
    )
    if change is None or change.business.owner is None:
        return None
    business, word = change.business, ("email" if is_email else "business name")
    if business.owner.check_password(password):
        return f"This {word} was changed {ago(change.created_at, now)}. Please use your new {word} to log in."
    when = _old_password_changed_at(business, password)
    if when:
        return (
            f"Your {word} was changed {ago(change.created_at, now)} and your password was changed "
            f"{ago(when, now)}. Please log in with your new {word} and new password."
        )
    return None
