"""Cleaning of social handles and numbers typed by owners and shoppers."""

import re

from django import forms

_PREFIX = re.compile(
    r"^(https?://)?(www\.|m\.)?(facebook\.com|fb\.com|m\.me)/",
    re.I,
)


def clean_handle(value, label="handle"):
    value = (value or "").strip()
    if not value:
        return ""
    value = _PREFIX.sub("", value).strip().strip("/").lstrip("@")
    value = value.split("?")[0].split("/")[0]
    if not re.fullmatch(r"[A-Za-z0-9._\-]{2,60}", value):
        raise forms.ValidationError(
            f"Enter just the {label} name, for example mystore (letters, numbers, dots, dashes)."
        )
    return value


_URL = re.compile(
    r"^(?:https?://)?(?:www\.|m\.|web\.|mbasic\.|l\.)?"
    r"(?:facebook\.com|fb\.com|fb\.me|messenger\.com/t|m\.me)/",
    re.I,
)


def _strip(value):
    """Removes spaces, a pasted link's start, the @, trailing slash and ?tracking part."""
    value = (value or "").strip().replace(" ", "")
    if not value:
        return "", False
    is_link = bool(_URL.match(value))
    return _URL.sub("", value), is_link


# First parts of Facebook addresses that are not anybody's username.
_NOT_PROFILES = {"share", "sharer", "sharer.php", "groups", "events", "watch", "reel", "stories",
                 "story.php", "photo", "photo.php", "profile.php", "marketplace"}


def clean_facebook(value, label="Facebook"):
    """'@name', 'name', 'facebook.com/name', 'm.me/name' and profile.php?id=123 -> 'name' (or '123')."""
    value, _ = _strip(value)
    if not value:
        return ""
    m = re.match(r"profile\.php\?(?:.*&)?id=(\d{5,})", value, re.I)
    if m:
        return m.group(1)
    value = re.sub(r"^(people|pages?)/[^/]+/(\d+).*$", r"\2", value, flags=re.I)  # facebook.com/people/Name/1000...
    value = re.sub(r"^p/[^/?]*?-(\d{5,})(?=$|[/?#]).*$", r"\1", value, flags=re.I)  # facebook.com/p/Name-1000...
    value = value.split("?")[0].split("#")[0].strip("/").lstrip("@")
    value = value.split("/")[0]
    if value.lower() in _NOT_PROFILES or not re.fullmatch(r"\d{5,}|[A-Za-z0-9.]{5,50}", value):
        raise forms.ValidationError(
            f"Enter your {label} @username (at least 5 letters or numbers; dots allowed), "
            "or paste the link to your profile."
        )
    return value


def clean_profile_link(value):
    """A shopper's Facebook / Messenger profile: a pasted link or a bare name -> the name or id kept."""
    if _strip(value)[0].lower().startswith("share/"):
        # "Copy link" in the Facebook app gives this; it does not say whose profile it is
        raise forms.ValidationError(
            "A Facebook share link cannot open a chat. Open your profile in a web browser and copy "
            "the address (like facebook.com/your.name), or type just your username."
        )
    try:
        return clean_facebook(value)
    except forms.ValidationError:
        raise forms.ValidationError(
            "Paste the link to your Facebook profile, for example https://www.facebook.com/your.name"
        ) from None


def facebook_url(handle):
    if handle.isdigit():
        return f"https://www.facebook.com/profile.php?id={handle}"
    return f"https://www.facebook.com/{handle}"


def messenger_url(handle):
    return f"https://m.me/{handle}"


def clean_intl_number(value):
    """WhatsApp and Viber links need the number with its country code, e.g. 639173927655."""
    raw = (value or "").strip()
    if not raw:
        return ""
    digits = re.sub(r"\D", "", raw)
    if not re.fullmatch(r"[0-9+()\-\s]+", raw):
        raise forms.ValidationError("Enter a number such as +63 917 392 7655.")
    if digits.startswith("0") and not raw.startswith("+"):
        digits = "63" + digits[1:]  # Philippine mobile number written the local way
    if not 9 <= len(digits) <= 15:
        raise forms.ValidationError("Enter the full number with its country code, e.g. +63 917 392 7655.")
    return digits
