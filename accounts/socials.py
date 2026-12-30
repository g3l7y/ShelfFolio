"""Social links pasted by owners and shoppers.

A person pastes links to their profiles (Facebook, Instagram, TikTok, X, YouTube ...). The site
works out which service each link belongs to, keeps a cleaned-up copy of the link, and shows the
service's icon. Tapping the icon just opens the link. Nothing is sent anywhere automatically.
"""

import re
from collections import namedtuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django import forms

MAX_LINKS = 12
MAX_LENGTH = 300

Platform = namedtuple("Platform", "key label icon hosts")

# icon = a Bootstrap Icons name (the pages load that icon font)
PLATFORMS = [
    Platform("facebook", "Facebook", "facebook", ("facebook.com", "fb.com", "fb.me")),
    Platform("messenger", "Messenger", "messenger", ("m.me", "messenger.com")),
    Platform("instagram", "Instagram", "instagram", ("instagram.com", "instagr.am")),
    Platform("x", "X", "twitter-x", ("x.com", "twitter.com")),
    Platform("tiktok", "TikTok", "tiktok", ("tiktok.com",)),
    Platform("youtube", "YouTube", "youtube", ("youtube.com", "youtu.be")),
    Platform("threads", "Threads", "threads", ("threads.net", "threads.com")),
    Platform("telegram", "Telegram", "telegram", ("t.me", "telegram.me")),
    Platform("whatsapp", "WhatsApp", "whatsapp", ("wa.me", "whatsapp.com")),
    Platform("viber", "Viber", "chat-dots-fill", ("viber.com",)),
    Platform("linkedin", "LinkedIn", "linkedin", ("linkedin.com",)),
    Platform("pinterest", "Pinterest", "pinterest", ("pinterest.com", "pin.it")),
    Platform("snapchat", "Snapchat", "snapchat", ("snapchat.com",)),
    Platform("reddit", "Reddit", "reddit", ("reddit.com",)),
    Platform("twitch", "Twitch", "twitch", ("twitch.tv",)),
    Platform("discord", "Discord", "discord", ("discord.com", "discord.gg")),
    Platform("github", "GitHub", "github", ("github.com",)),
    Platform("spotify", "Spotify", "spotify", ("spotify.com",)),
    Platform("shopee", "Shopee", "bag-fill", ("shopee.ph", "shopee.com")),
    Platform("lazada", "Lazada", "bag-fill", ("lazada.com.ph", "lazada.com")),
]
WEBSITE = Platform("website", "Website", "globe2", ())
BY_KEY = {p.key: p for p in PLATFORMS + [WEBSITE]}
BY_LABEL = {p.label: p for p in PLATFORMS + [WEBSITE]}

_NOISE = {"fbclid", "igsh", "igshid", "mibextid", "si", "ref", "ref_src", "ref_url", "gclid", "feature"}
_HOST_PREFIX = re.compile(r"^(www|m|web|mbasic|mobile|l|lm)\.")
_BARE_DOMAIN = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+(:\d+)?(/|$|\?)", re.I)


def _strip_prefix(host):
    """'www.facebook.com' -> 'facebook.com', but 'm.me' stays 'm.me'."""
    stripped = _HOST_PREFIX.sub("", host)
    return stripped if "." in stripped else host


def _host(url):
    return _strip_prefix((urlsplit(url).hostname or "").lower())


def platform_of(url):
    """The Platform a link belongs to (a plain website when it is not a known service)."""
    host = _host(url)
    for platform in PLATFORMS:
        if any(host == h or host.endswith("." + h) for h in platform.hosts):
            return platform
    return WEBSITE


def clean_link(raw):
    """One pasted link -> its tidy https address. Raises ValueError with a message for the person."""
    value = (raw or "").strip().strip("<>\"'")
    if not value:
        raise ValueError("empty")
    if re.search(r"\s", value):
        raise ValueError(f"\"{value[:40]}\" has a space in it. Add one link at a time.")
    if value.startswith("@"):
        raise ValueError(f"\"{value[:40]}\" is only a name. Paste the whole link, for example instagram.com/yourname.")
    if not re.match(r"^[a-z][a-z0-9+.-]*://", value, re.I):
        if not _BARE_DOMAIN.match(value):
            raise ValueError(f"\"{value[:40]}\" is not a link. Paste the whole address, for example facebook.com/yourname.")
        value = "https://" + value
    parts = urlsplit(value)
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() not in ("http", "https") or "." not in host:
        raise ValueError(f"\"{value[:40]}\" is not a web link.")
    if parts.username or parts.password:
        raise ValueError(f"\"{value[:40]}\" is not a valid link.")
    host = _strip_prefix(host)
    if host in ("facebook.com", "instagram.com", "tiktok.com", "youtube.com", "linkedin.com"):
        host = "www." + host
    query = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if not k.lower().startswith("utm_") and k.lower() not in _NOISE
    ]
    path = parts.path if parts.path != "/" else ""
    out = urlunsplit(("https", host + (f":{parts.port}" if parts.port else ""), path, urlencode(query), ""))
    if len(out) > MAX_LENGTH:
        raise ValueError("That link is too long. Paste the short address of your profile.")
    return out


def parse_links(text):
    """A box of pasted links (one per line, or separated by commas or spaces) -> (links, problems)."""
    links, problems = [], []
    for chunk in re.split(r"[\n\r,;]+", text or ""):
        chunk = chunk.strip()
        if not chunk:
            continue
        # a line may also hold several links separated by spaces
        pieces = chunk.split() if all(re.match(r"^(https?://|[\w-]+\.[\w.-]+/?)", p, re.I) for p in chunk.split()) else [chunk]
        for piece in pieces:
            try:
                link = clean_link(piece)
            except ValueError as exc:
                problems.append(str(exc))
                continue
            if link not in links:
                links.append(link)
    if len(links) > MAX_LINKS:
        problems.append(f"Please keep it to {MAX_LINKS} links.")
        links = links[:MAX_LINKS]
    return links, problems


def clean_links_field(text):
    """For form fields: the cleaned list of links, or a ValidationError naming what is wrong."""
    links, problems = parse_links(text)
    if problems:
        raise forms.ValidationError(problems)
    return links


def as_text(links):
    """The list back into the box, one link per line."""
    return "\n".join(links or [])


def buttons(urls):
    """[(label, url)] to show as icon buttons: exactly one per pasted link, nothing more."""
    out = []
    for url in urls or []:
        platform = platform_of(url)
        if platform.key == "website":
            label = _host(url)
            out.append((label or "Website", url))
            continue
        out.append((platform.label, url))
    return out


def icon_for(label):
    """Bootstrap Icons name for a button label (built-in labels such as Call and Email included)."""
    if label in BY_LABEL:
        return BY_LABEL[label].icon
    return {"Call": "telephone-fill", "Email": "envelope-fill"}.get(label, "globe2")


class SocialLinksField(forms.CharField):
    """A box where links are pasted, one per line. Its cleaned value is the list of tidy links."""

    def __init__(self, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("max_length", MAX_LINKS * (MAX_LENGTH + 2))
        kwargs.setdefault("widget", forms.Textarea(attrs={
            "rows": 3, "inputmode": "url", "autocomplete": "off", "spellcheck": "false",
            "placeholder": "https://www.facebook.com/your.name\nhttps://www.instagram.com/your.name",
        }))
        super().__init__(**kwargs)

    def prepare_value(self, value):
        return as_text(value) if isinstance(value, (list, tuple)) else (value or "")

    def clean(self, value):
        return clean_links_field(super().clean(value))
