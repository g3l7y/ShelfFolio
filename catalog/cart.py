"""A simple session-based shopping cart, kept separately for each business."""

from decimal import Decimal
from hashlib import sha256

from .models import Variant

PACK, PIECE = "pack", "piece"
MAX_QTY = 999
MAX_ITEM_NOTE = 1000


def unit_price(variant, mode):
    return variant.pack_price if mode == PACK else variant.piece_price


def can_sell(business, variant, mode):
    """True when this business sells this size this way and it can actually be bought."""
    return is_listed(business, variant, mode) and not variant.is_out_of_stock


def is_listed(business, variant, mode):
    """Sold this way by the store (stock aside). A listed line that ran out stays in the cart."""
    if mode == PACK:
        allowed = variant.product.option("sell_pack", business)
    elif mode == PIECE:
        allowed = variant.product.option("sell_retail", business)
    else:
        return False
    return (
        allowed
        and variant.is_active
        and variant.product.is_active
        and variant.product.business_id == business.pk
        and unit_price(variant, mode) is not None
    )


def _lines_of(session, business):
    return session.setdefault("cart", {}).setdefault(business.slug, {})


def _notes_of(session, business):
    return session.setdefault("cart_notes", {}).setdefault(business.slug, {})


def _line_key(variant_id, mode, note):
    base = f"{variant_id}:{mode}"
    return f"{base}:{sha256(note.encode()).hexdigest()[:16]}" if note else base


def add(session, business, variant, mode, qty, note=""):
    lines = _lines_of(session, business)
    note = note.strip()[:MAX_ITEM_NOTE]
    key = _line_key(variant.pk, mode, note)
    lines[key] = min(int(lines.get(key, 0)) + qty, MAX_QTY)
    if note:
        _notes_of(session, business)[key] = note
    session.modified = True


def set_qty(session, business, key, qty):
    lines = _lines_of(session, business)
    if key in lines:
        if qty <= 0:
            del lines[key]
            _notes_of(session, business).pop(key, None)
        else:
            lines[key] = min(qty, MAX_QTY)
        session.modified = True


def options_for(business, product):
    """Every way this product can be bought right now, as (key, label, variant, mode)."""
    result = []
    variants = product.variants.filter(is_active=True).select_related("product")
    for variant in sorted(variants, key=lambda v: (v.label, v.pk)):
        for mode in (PACK, PIECE):
            if can_sell(business, variant, mode):
                label = variant.label + (" - Per piece" if mode == PIECE else "")
                result.append((f"{variant.pk}:{mode}", label, variant, mode))
    return result


def change_option(session, business, key, new_key):
    """Swap a cart line to another way of buying the same product; merges with an existing line."""
    lines = _lines_of(session, business)
    if key not in lines or new_key == ":".join(key.split(":")[:2]):
        return False
    try:
        vid, mode = new_key.split(":")
        new_variant = Variant.objects.select_related("product").get(
            pk=int(vid), product__business=business
        )
        old_variant = Variant.objects.get(pk=int(key.split(":")[0]), product__business=business)
    except (ValueError, Variant.DoesNotExist):
        return False
    if new_variant.product_id != old_variant.product_id or not can_sell(
        business, new_variant, mode
    ):
        return False
    qty = int(lines.pop(key))
    note = _notes_of(session, business).pop(key, "")
    add(session, business, new_variant, mode, qty, note)
    session.modified = True
    return True


def remove_many(session, business, keys):
    lines = _lines_of(session, business)
    for key in keys:
        lines.pop(key, None)
        _notes_of(session, business).pop(key, None)
    session.modified = True


def clear(session, business):
    session.get("cart", {}).pop(business.slug, None)
    session.get("cart_notes", {}).pop(business.slug, None)
    session.modified = True


def items(session, business, include_unavailable=False):
    """Cart lines that can be bought. Items the store stopped selling drop out; items that are
    only out of stock stay when include_unavailable is set (flagged available=False)."""
    lines = session.get("cart", {}).get(business.slug, {})
    ids = {int(k.split(":")[0]) for k in lines}
    variants = {
        v.pk: v
        for v in Variant.objects.filter(pk__in=ids, product__business=business).select_related(
            "product"
        )
    }
    result = []
    for key, qty in lines.items():
        vid, mode = key.split(":")[:2]
        variant = variants.get(int(vid))
        if variant is None or not is_listed(business, variant, mode):
            continue
        available = not variant.is_out_of_stock
        if not available and not include_unavailable:
            continue
        price = unit_price(variant, mode)
        shown = variant.product.option(
            "show_pack_price" if mode == PACK else "show_retail_price", business
        )
        opts = [
            {"key": k, "label": lab, "price": unit_price(v, m) if show_for(v, m, business) else None}
            for k, lab, v, m in options_for(business, variant.product)
        ]
        if not available:
            # keep the line's own (sold-out) option visible so the shopper can switch away from it
            own = variant.label + (" - Per piece" if mode == PIECE else "")
            opts.insert(0, {"key": f"{vid}:{mode}", "label": f"{own} (out of stock)", "price": None, "out": True})
        result.append(
            {
                "key": key,
                "option_key": f"{vid}:{mode}",
                "item_note": session.get("cart_notes", {}).get(business.slug, {}).get(key, ""),
                "available": available,
                "options": opts,
                "variant": variant,
                "mode": mode,
                "mode_label": "Pack" if mode == PACK else "Per piece",
                "qty": qty,
                # prices the owner hides are never put on the page
                "unit_price": price if shown else None,
                "total": price * qty if shown else None,
                "raw_total": price * qty,
            }
        )
    return result


def show_for(variant, mode, business):
    return variant.product.option("show_pack_price" if mode == PACK else "show_retail_price", business)


def totals(lines):
    """Grand total, or None if any line's price is hidden (a partial total would mislead)."""
    if not lines or any(line["total"] is None for line in lines):
        return None
    return sum((line["total"] for line in lines), Decimal("0"))
