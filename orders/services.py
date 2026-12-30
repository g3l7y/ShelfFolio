"""Order rules: delivery area and fee, placing an order from the cart, and contact links."""

import re
import unicodedata
from decimal import Decimal
from urllib.parse import quote

from django.db import transaction

from accounts import socials
from catalog import cart as cart_module

from .models import Order, OrderItem, OrderNote, OrderSettings, StatusChange


def _norm(text):
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"\bcity of\b|\bcity\b|\bmunicipality of\b", " ", text)
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def area_pairs(settings_obj):
    """The free-delivery places as (city, province) pairs, both normalised.

    One place per line, written "City, Province" (the owner picks them from dropdowns). A line
    with only a city matches that city in any province."""
    pairs = []
    for line in re.split(r"[\n;]", settings_obj.local_areas or ""):
        pieces = [x for x in line.split(",")]
        city = _norm(pieces[0]) if pieces else ""
        province = _norm(pieces[1]) if len(pieces) > 1 else ""
        if city and (city, province) not in pairs:
            pairs.append((city, province))
    return pairs


def local_names(settings_obj):
    """The towns inside the free-delivery area, normalised."""
    return {c for c, _p in area_pairs(settings_obj)}


def area_labels(settings_obj):
    """The free-delivery places as readable 'City, Province' texts for the shopper."""
    return [x.strip() for x in re.split(r"[\n;]", settings_obj.local_areas or "") if x.strip()]


def is_local(settings_obj, city, province=""):
    """True when `city` (in `province`, if given) is a delivery-area place (accents, capitals and 'City' ignored)."""
    city_n, prov_n = _norm(city), _norm(province)
    if not city_n:
        return False
    return any(c == city_n and (not p or not prov_n or p == prov_n) for c, p in area_pairs(settings_obj))


PAY_LABELS = {
    "in_person": "Pay in Person When You Pick Up",
    "cod": "Cash on Delivery",
    "online": "Pay Online First (the store will send you the payment details)",
}


def assess(settings_obj, fulfilment, city, province=""):
    """The rules for one choice: where it falls, whether it is blocked, how it is delivered and paid.

    Returns a dict with: zone ("pickup", "home" or "outside"), blocked (bool), delivery_by
    ("", "owner" or "platform"), platform (name), pay_options ([(value, label)]), pay_note.
    """
    s = settings_obj
    if fulfilment == Order.Fulfilment.PICKUP:
        pay = [("in_person", PAY_LABELS["in_person"])]
        if s.accept_online_local:
            pay.append(("online", PAY_LABELS["online"]))
        return {"zone": "pickup", "blocked": False, "delivery_by": "", "platform": "",
                "pay_options": pay, "pay_note": ""}
    if is_local(s, city, province):
        pay = [("cod", "Cash on Delivery (pay when it arrives)")]
        if s.accept_online_local:
            pay.append(("online", PAY_LABELS["online"]))
        return {"zone": "home", "blocked": False, "delivery_by": "owner", "platform": "",
                "pay_options": pay, "pay_note": ""}
    blocked = not s.allow_outside
    by = s.outside_delivered_by
    options = (["online"] if s.accept_online else []) + (["cod"] if s.accept_cod else [])
    options = options or ["cod"]  # the owner form never allows neither; this is only a safety net
    return {"zone": "outside", "blocked": blocked, "delivery_by": by,
            "platform": (s.delivery_platform or "a delivery platform") if by == s.DeliveredBy.PLATFORM else "",
            "pay_options": [(o, PAY_LABELS[o]) for o in options], "pay_note": s.outside_pay_note}


def blocked_message(business, settings_obj):
    """A friendly sentence for a shopper whose address the owner does not serve."""
    places = "; ".join(area_labels(settings_obj))
    return (f"Sorry, {business.name} can't deliver to that address. We only deliver to {places or 'our own area'}. "
            + ("You can choose Pickup instead, or contact" if settings_obj.allow_pickup else "Please contact")
            + " the owner to ask what can be arranged.")


def quote_delivery(settings_obj, fulfilment, city, province=""):
    """(is_local, fee or None, estimate text) for this choice. Pickup is always free."""
    if fulfilment == Order.Fulfilment.PICKUP:
        return True, Decimal("0"), settings_obj.pickup_estimate
    if is_local(settings_obj, city, province):
        return True, settings_obj.local_fee, settings_obj.local_estimate
    return False, settings_obj.outside_fee, settings_obj.outside_estimate


def delivery_config(settings_obj):
    """What the checkout page script needs to show the fee and estimate as the shopper types."""
    return {
        "local": sorted(local_names(settings_obj)),
        "local_pairs": [list(p) for p in area_pairs(settings_obj)],
        "local_places": area_labels(settings_obj),
        "local_fee": str(settings_obj.local_fee),
        "local_estimate": settings_obj.local_estimate,
        "outside_fee": None if settings_obj.outside_fee is None else str(settings_obj.outside_fee),
        "outside_estimate": settings_obj.outside_estimate,
        "pickup_estimate": settings_obj.pickup_estimate,
        "allow_outside": settings_obj.allow_outside,
        "outside_by": settings_obj.outside_delivered_by,
        "platform": settings_obj.delivery_platform or "a delivery platform",
        "accept_online": settings_obj.accept_online,
        "accept_online_local": settings_obj.accept_online_local,
        "accept_cod": settings_obj.accept_cod or not settings_obj.accept_online,
        "outside_pay_note": settings_obj.outside_pay_note,
    }


@transaction.atomic
def place_order(business, lines, data, customer=None):
    """Create the order, its items and its first history line from the checked cart lines."""
    s = OrderSettings.for_business(business)
    fulfilment = data["fulfilment"]
    local, fee, estimate = quote_delivery(s, fulfilment, data.get("city", ""), data.get("province", ""))
    rules = assess(s, fulfilment, data.get("city", ""), data.get("province", ""))
    allowed = [v for v, _l in rules["pay_options"]]
    payment = data.get("payment") if data.get("payment") in allowed else allowed[0]
    order = Order.objects.create(
        business=business,
        customer=customer,
        name=data["name"],
        phone=data["phone"],
        email=data.get("email", ""),
        social_urls=data.get("social_urls", []),
        notify_via=",".join(data.get("notify_via", [])),
        fulfilment=fulfilment,
        street=data.get("street", "") if fulfilment == Order.Fulfilment.DELIVERY else "",
        barangay=data.get("barangay", "") if fulfilment == Order.Fulfilment.DELIVERY else "",
        city=data.get("city", "") if fulfilment == Order.Fulfilment.DELIVERY else "",
        province=data.get("province", "") if fulfilment == Order.Fulfilment.DELIVERY else "",
        is_local=local,
        delivery_fee=fee if fulfilment == Order.Fulfilment.DELIVERY else Decimal("0"),
        estimate=estimate,
        delivery_by=rules["delivery_by"],
        delivery_platform=rules["platform"] if rules["delivery_by"] == "platform" else "",
        payment_method=payment,
        payment_note=rules["pay_note"] if payment == "cod" and rules["zone"] == "outside" else "",
    )
    for line in lines:
        variant = line["variant"]
        OrderItem.objects.create(
            order=order,
            variant=variant,
            product=variant.product,
            name=variant.product.name,
            detail=f"{variant.label}, {line['mode_label'].lower()}",
            shopper_note=line.get("item_note", ""),
            qty=line["qty"],
            unit_price=cart_module.unit_price(variant, line["mode"]),
            price_shown=line["unit_price"] is not None,
        )
    if data.get("notes"):
        OrderNote.objects.create(order=order, who=OrderNote.Who.SHOPPER, body=data["notes"])
    StatusChange.objects.create(order=order, old_status="", new_status=order.status, by="shopper")
    return order


def contact_links(order):
    """Click-to-open links the owner can use to reach the shopper by hand."""
    links = []
    digits = re.sub(r"[^\d+]", "", order.phone)
    if digits:
        links.append(("Call", f"tel:{digits}"))
        links.append(("Text Message", f"sms:{digits}"))
    if order.email:
        subject = quote(f"Your order {order.reference}")
        links.append(("Email", f"mailto:{order.email}?subject={subject}"))
    return links + socials.buttons(order.social_urls)


def suggest_items(business, query, limit=10):
    """Product names (with a size, when there is one) matching what someone types in an "add an item" box."""
    from django.db.models import Q

    from catalog.models import Variant

    query = " ".join((query or "").split())[:100]
    if not query:
        return []
    rows = Variant.objects.filter(product__business=business, product__is_active=True, is_active=True)
    for word in query.split():
        rows = rows.filter(Q(product__name__icontains=word) | Q(product__brand__icontains=word)
                           | Q(variant_name__icontains=word) | Q(pack_unit__icontains=word))
    out, seen = [], set()
    for v in rows.select_related("product").order_by("product__name", "variant_name", "pack_unit")[:80]:
        size = " ".join(x for x in (v.variant_name, v.pack_unit) if x and x.lower() != "standard").strip()
        key = (v.product.name, size)
        if key in seen:
            continue
        seen.add(key)
        out.append({"name": v.product.name, "size": size, "variant": v.pk})
        if len(out) >= limit:
            break
    return out


def _item_norm(text):
    return re.sub(r"[^a-z0-9/]+", " ", (text or "").lower()).strip()


def _match_by_name(rows, name, unit=""):
    """Find the one catalog size a typed name means: ignores case, spacing, punctuation and a trailing
    "(1 DOZ)"; when a product has several sizes, the typed unit or the text in brackets picks one."""
    base = re.sub(r"\s*\([^)]*\)\s*$", "", name or "").strip()
    hint = _item_norm(unit) or _item_norm(" ".join(re.findall(r"\(([^)]*)\)\s*$", name or "")))
    want = _item_norm(base)
    if not want:
        return None
    first_word = want.split()[0]
    pool = [v for v in rows.filter(product__name__icontains=first_word).select_related("product")[:300]
            if _item_norm(v.product.name) == want]
    if len(pool) > 1 and hint:
        words = {w[:3] for w in hint.split() if w.isalpha()}  # "dozen" ~ "doz", "boxes" ~ "box"

        def fits(v):
            return any(w[:3] in words for w in _item_norm(f"{v.variant_name} {v.pack_unit}").split() if w.isalpha())

        pool = [v for v in pool if fits(v)] or pool
    return pool[0] if len(pool) == 1 else None


PIECE_WORDS = {"piece", "pieces", "pc", "pcs", "each", "retail"}


def resolve_item(business, name, variant_id=None, unit=""):
    """Is a typed order item really one of the store's products? Returns (variant or None, price or None).

    A suggestion the shopper picked (variant_id) wins. Otherwise a typed name that matches exactly one
    product with a single size counts too. Anything else is "not in the shop": no price until the owner sets one."""
    from catalog.models import Variant

    rows = Variant.objects.filter(product__business=business, product__is_active=True, is_active=True)
    variant = None
    if str(variant_id or "").isdigit():
        variant = rows.filter(pk=int(variant_id)).select_related("product").first()
    elif name:
        variant = _match_by_name(rows, name, unit)
    if variant is None:
        return None, None
    want_piece = (unit or "").strip().lower() in PIECE_WORDS
    first, second = (variant.piece_price, variant.pack_price) if want_piece else (variant.pack_price, variant.piece_price)
    return variant, first if first is not None else second
