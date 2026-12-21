"""Order rules: delivery area and fee, placing an order from the cart, and contact links."""

import re
import unicodedata
from decimal import Decimal
from urllib.parse import quote

from django.db import transaction

from catalog import cart as cart_module

from .models import Order, OrderItem, OrderNote, OrderSettings, StatusChange


def _norm(text):
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"\bcity of\b|\bcity\b|\bmunicipality of\b", " ", text)
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def local_names(settings_obj):
    """The towns inside the free-delivery area, normalised (one per line or comma)."""
    parts = re.split(r"[\n;]", settings_obj.local_areas or "")
    names = set()
    for part in parts:
        for piece in part.split(","):
            n = _norm(piece)
            if n:
                names.add(n)
    return names


def is_local(settings_obj, city):
    """True when `city` is one of the delivery-area towns (accents, capitals and 'City' ignored)."""
    city_n = _norm(city)
    return bool(city_n) and city_n in local_names(settings_obj)


PAY_LABELS = {
    "in_person": "Pay in person when you pick up",
    "cod": "Cash on delivery",
    "online": "Pay online first (the store will send you the payment details)",
}


def assess(settings_obj, fulfilment, city, province=""):
    """The rules for one choice: where it falls, whether it is blocked, how it is delivered and paid.

    Returns a dict with: zone ("pickup", "home" or "outside"), blocked (bool), delivery_by
    ("", "owner" or "platform"), platform (name), pay_options ([(value, label)]), pay_note.
    """
    s = settings_obj
    if fulfilment == Order.Fulfilment.PICKUP:
        return {"zone": "pickup", "blocked": False, "delivery_by": "", "platform": "",
                "pay_options": [("in_person", PAY_LABELS["in_person"])], "pay_note": ""}
    if is_local(s, city):
        return {"zone": "home", "blocked": False, "delivery_by": "owner", "platform": "",
                "pay_options": [("cod", "Cash on delivery (pay when it arrives)")], "pay_note": ""}
    blocked = not s.allow_outside
    by = s.outside_delivered_by
    options = (["online"] if s.accept_online else []) + (["cod"] if s.accept_cod else [])
    options = options or ["cod"]  # the owner form never allows neither; this is only a safety net
    return {"zone": "outside", "blocked": blocked, "delivery_by": by,
            "platform": (s.delivery_platform or "a delivery platform") if by == s.DeliveredBy.PLATFORM else "",
            "pay_options": [(o, PAY_LABELS[o]) for o in options], "pay_note": s.outside_pay_note}


def blocked_message(business, settings_obj):
    """A friendly sentence for a shopper whose address the owner does not serve."""
    places = ", ".join(p.strip() for p in re.split(r"[\n;]", settings_obj.local_areas or "") if p.strip())
    return (f"Sorry, {business.name} can't deliver to that address. We only deliver to {places or 'our own area'}. "
            + ("You can choose Pickup instead, or contact" if settings_obj.allow_pickup else "Please contact")
            + " the owner to ask what can be arranged.")


def quote_delivery(settings_obj, fulfilment, city):
    """(is_local, fee or None, estimate text) for this choice. Pickup is always free."""
    if fulfilment == Order.Fulfilment.PICKUP:
        return True, Decimal("0"), settings_obj.pickup_estimate
    if is_local(settings_obj, city):
        return True, settings_obj.local_fee, settings_obj.local_estimate
    return False, settings_obj.outside_fee, settings_obj.outside_estimate


def delivery_config(settings_obj):
    """What the checkout page script needs to show the fee and estimate as the shopper types."""
    return {
        "local": sorted(local_names(settings_obj)),
        "local_fee": str(settings_obj.local_fee),
        "local_estimate": settings_obj.local_estimate,
        "outside_fee": None if settings_obj.outside_fee is None else str(settings_obj.outside_fee),
        "outside_estimate": settings_obj.outside_estimate,
        "pickup_estimate": settings_obj.pickup_estimate,
        "allow_outside": settings_obj.allow_outside,
        "outside_by": settings_obj.outside_delivered_by,
        "platform": settings_obj.delivery_platform or "a delivery platform",
        "accept_online": settings_obj.accept_online,
        "accept_cod": settings_obj.accept_cod or not settings_obj.accept_online,
        "outside_pay_note": settings_obj.outside_pay_note,
    }


@transaction.atomic
def place_order(business, lines, data, customer=None):
    """Create the order, its items and its first history line from the checked cart lines."""
    s = OrderSettings.for_business(business)
    fulfilment = data["fulfilment"]
    local, fee, estimate = quote_delivery(s, fulfilment, data.get("city", ""))
    rules = assess(s, fulfilment, data.get("city", ""), data.get("province", ""))
    allowed = [v for v, _l in rules["pay_options"]]
    payment = data.get("payment") if data.get("payment") in allowed else allowed[0]
    order = Order.objects.create(
        business=business,
        customer=customer,
        name=data["name"],
        phone=data["phone"],
        email=data.get("email", ""),
        messenger=data.get("messenger", ""),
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
            qty=line["qty"],
            unit_price=cart_module.unit_price(variant, line["mode"]),
            price_shown=line["unit_price"] is not None,
        )
    if data.get("notes"):
        OrderNote.objects.create(order=order, who=OrderNote.Who.SHOPPER, body=data["notes"])
    StatusChange.objects.create(order=order, old_status="", new_status=order.status, by="shopper")
    return order


def clean_handle(value):
    """'@name', 'facebook.com/name' and 'name' all become 'name'."""
    value = (value or "").strip().rstrip("/")
    value = re.sub(r"^https?://(www\.)?(m\.)?(facebook\.com|fb\.com|m\.me)/", "", value)
    return value.lstrip("@").split("?")[0]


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
    if order.messenger:
        links.append(("Messenger", f"https://m.me/{quote(clean_handle(order.messenger))}"))
    return links


def link_urls(order=None, settings_obj=None):
    """Tap-to-link addresses: one message to the shop's page tells ShelfFolio who to alert.

    Returns {"messenger": url} for the channels that are really connected
    (only the ones the person actually chose, if an order is given).
    """
    from django.conf import settings as dj

    from .channels import status
    from .meta_webhook import order_link_ref

    ref = order_link_ref(order) if order is not None else settings_obj.ensure_link_code()
    out = {}
    if dj.META_PAGE_ID and status("messenger")[0] == "connected":
        out["messenger"] = f"https://m.me/{dj.META_PAGE_ID}?ref={quote(ref)}"
    return out
