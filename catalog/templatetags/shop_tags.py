from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def peso(value):
    """Format money as ₱1,050.00. Empty (NULL) prices give an empty string."""
    if value is None or value == "":
        return ""
    return f"₱{Decimal(value):,.2f}"


@register.filter
def in_set(value, container):
    """True when value is in container (used to tell whether a product is on the wishlist)."""
    return value in (container or ())


@register.filter
def shows_pack(product, business):
    """Whether the pack/unit price of this product may be shown (product choice, else store)."""
    return product.option("show_pack_price", business)


def sf_reverse(request, name, *args):
    """Link to a page of the current storefront (/shelffolio/<business>/...).

    Pages that belong to no business (such as a 404 on a mistyped address) fall back to the
    original store so the page chrome still has working links.
    """
    from django.conf import settings
    from django.urls import reverse

    business = getattr(request, "business", None)
    slug = business.slug if business else settings.DEFAULT_BUSINESS_SLUG
    return reverse(f"storefront:{name}", args=[slug, *args])


@register.simple_tag(takes_context=True)
def sfurl(context, name, *args):
    return sf_reverse(context["request"], name, *args)


_SMALL_WORDS = {
    "a", "an", "the", "of", "and", "or", "to", "in", "for", "on", "at", "by", "with",
    "but", "nor", "as", "if", "so", "up", "via", "per", "vs",
}
_UNITS = {"pc", "pcs", "kg", "g", "ml", "l", "mg", "oz", "lb", "lbs", "cm", "mm", "m"}


def _title_word(word, force):
    import re

    m = re.match(r"^([^A-Za-z0-9]*)(.*?)([^A-Za-z0-9]*)$", word, re.S)
    pre, core, post = m.groups()
    if not core:
        return word
    low = core.lower()
    if low in _UNITS or any(c.isdigit() for c in core):
        return word
    if (core.isupper() and len(core) > 1) or any(c.isupper() for c in core[1:]):
        return word  # acronyms and mixed case (PNG, WebP)
    if not force and low in _SMALL_WORDS:
        return pre + low + post
    return pre + core[0].upper() + core[1:] + post


@register.filter
def titlecase(value):
    """Title case for labels: 'Add a new variant' -> 'Add a New Variant'.

    Small words (a, an, the, of, and, or, to, in, for, on, at, by, with ...)
    stay lowercase unless first or last; acronyms and units are left alone.
    """
    import re

    text = str(value)
    parts = re.split(r"(\s+)", text)
    idx = [i for i, p in enumerate(parts) if p.strip()]
    prev_colon = False
    for n, i in enumerate(idx):
        force = n == 0 or n == len(idx) - 1 or prev_colon
        parts[i] = _title_word(parts[i], force)
        prev_colon = parts[i].endswith(":")
    return "".join(parts)


@register.simple_tag
def static_v(path):
    """Static file URL with the file's modified time added, so browsers fetch fresh CSS after a change."""
    from django.contrib.staticfiles import finders
    from django.templatetags.static import static

    url = static(path)
    found = finders.find(path)
    if isinstance(found, str):
        import os

        try:
            return f"{url}?v={int(os.path.getmtime(found))}"
        except OSError:
            pass
    return url

@register.simple_tag(takes_context=True)
def page_links(context, page, param="page"):
    request = context["request"]
    def url(number=None, size=None):
        params = request.GET.copy()
        params.pop("open", None)
        if number is not None:
            params[param] = number
            params.setdefault("per_page", page.paginator.per_page)
        if size is not None:
            params["per_page"] = size
            params.pop(param, None)
        return "?" + params.urlencode()
    links = []
    for number in page.paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1):
        links.append({"label": number, "url": url(number) if isinstance(number, int) else "", "current": number == page.number})
    return {
        "links": links,
        "previous": url(page.previous_page_number()) if page.has_previous() else "",
        "next": url(page.next_page_number()) if page.has_next() else "",
        "first": page.start_index(), "last": page.end_index(),
        "sizes": [{"label": n, "url": url(size=n), "current": n == page.paginator.per_page}
                  for n in getattr(page, "available_sizes", (10, 20))],
    }
