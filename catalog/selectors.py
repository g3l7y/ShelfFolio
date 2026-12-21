"""Database queries used by the storefront (kept out of views so they are easy to test)."""

import re
from difflib import SequenceMatcher

from django.db.models import Case, Count, F, Min, Q, When
from django.db.models.functions import Coalesce, Least

from .models import Product, Variant

# A variant is "available" when it is active, marked in stock, and its tracked
# quantity (if any) is above zero.
ACTIVE = Q(variants__is_active=True)
AVAILABLE = (
    ACTIVE
    & Q(variants__in_stock=True)
    & (Q(variants__stock_qty__isnull=True) | Q(variants__stock_qty__gt=0))
)


def _lowest(price_field, sold, shown, variant_filter):
    """Lowest price of the variants that are sold this way, shown, and match the filter."""
    return Min(
        Case(When(Q(**{sold: True, shown: True}), then=F(price_field))),
        filter=variant_filter,
    )


def storefront_products(business=None):
    """Visible products with counts and the 'from' price, ready for cards.

    The 'from' price is the lowest price a shopper can actually buy at: pack prices count
    only when the product sells packs, per-piece prices only when it sells per piece, and
    prices the owner hides never count. A product's own choice wins over the store's.
    """
    products = Product.objects.filter(is_active=True)
    if business is not None:
        products = products.filter(business=business)
    piece_ok = Q(eff_show_piece=True)
    pack_avail = _lowest("variants__pack_price", "eff_sell_pack", "eff_show_pack", AVAILABLE)
    pack_any = _lowest("variants__pack_price", "eff_sell_pack", "eff_show_pack", ACTIVE)
    piece_avail = Min(
        Case(When(piece_ok & Q(eff_sell_piece=True), then=F("variants__piece_price"))),
        filter=AVAILABLE,
    )
    piece_any = Min(
        Case(When(piece_ok & Q(eff_sell_piece=True), then=F("variants__piece_price"))),
        filter=ACTIVE,
    )
    return (
        products
        .select_related("category")
        .annotate(
            eff_sell_pack=Coalesce("sell_pack", "business__sell_pack"),
            eff_sell_piece=Coalesce("sell_retail", "business__sell_retail"),
            eff_show_pack=Coalesce("show_pack_price", "business__show_pack_price"),
            eff_show_piece=Coalesce("show_retail_price", "business__show_retail_price"),
        )
        .annotate(
            n_variants=Count("variants", filter=ACTIVE),
            n_available=Count("variants", filter=AVAILABLE),
            n_groups=Count("variants__variant_name", distinct=True, filter=ACTIVE),
            pack_avail=pack_avail,
            pack_any=pack_any,
            piece_avail=piece_avail,
            piece_any=piece_any,
        )
        .annotate(
            price_avail=_cheaper("pack_avail", "piece_avail"),
            price_any=_cheaper("pack_any", "piece_any"),
        )
        .annotate(price_from=Coalesce("price_avail", "price_any"))
    )


def _cheaper(a, b):
    """The smaller of two possibly-missing prices (SQLite's LEAST gives NULL on any NULL)."""
    return Case(
        When(**{f"{a}__isnull": True}, then=F(b)),
        When(**{f"{b}__isnull": True}, then=F(a)),
        default=Least(F(a), F(b)),
    )


SORTS = {
    "name": ("Name A to Z", ["name"]),
    "price_asc": ("Price: low to high", [F("price_from").asc(nulls_last=True), "name"]),
    "price_desc": ("Price: high to low", [F("price_from").desc(nulls_last=True), "name"]),
}


def name_match(word):
    """Product matches a word by its name, brand, or any of its variants' names."""
    variant_hits = Variant.objects.filter(
        Q(source_name__icontains=word) | Q(variant_name__icontains=word)
    ).values("product_id")
    return Q(name__icontains=word) | Q(brand__icontains=word) | Q(pk__in=variant_hits)


def tokens(text):
    return re.findall(r"\w+", (text or "").lower())


def search_products(queryset, text, business=None):
    """Search product names (and brands). Returns (queryset, used_fuzzy).

    1. Every word typed must appear in the name or brand (case-insensitive).
    2. If nothing matches, fall back to a typo-tolerant match.
    """
    words = tokens(text)
    if not words:
        return queryset, False

    exact = queryset
    for word in words:
        exact = exact.filter(name_match(word))
    if exact.exists():
        return exact, False

    ids = fuzzy_ids(words, business=business)
    return queryset.filter(pk__in=ids), True


def fuzzy_ids(words, cutoff=0.75, business=None):
    products = Product.objects.filter(is_active=True)
    variants = Variant.objects.filter(product__is_active=True)
    if business is not None:
        products = products.filter(business=business)
        variants = variants.filter(product__business=business)
    rows = products.values_list("pk", "name", "brand")
    extra = {}
    for pk, source in variants.values_list("product_id", "source_name"):
        extra.setdefault(pk, set()).update(tokens(source))
    matched = []
    for pk, name, brand in rows:
        name_words = set(tokens(f"{name} {brand or ''}")) | extra.get(pk, set())
        total = 0.0
        for word in words:
            best = 0.0
            for candidate in name_words:
                if len(word) >= 3 and (
                    word in candidate or candidate in word and len(candidate) >= 4
                ):
                    score = 0.9
                else:
                    score = SequenceMatcher(None, word, candidate).ratio()
                best = max(best, score)
            if best < cutoff:
                total = 0.0
                break
            total += best
        if total:
            matched.append((total / len(words), pk))
    matched.sort(reverse=True)
    return [pk for _, pk in matched[:200]]
