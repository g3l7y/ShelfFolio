"""Printable documents: an order checklist, a combined picking list and the two stock lists.

Each builder returns one plain dict (a "document"). The same dict is shown as an HTML page
(for printing) and is embedded as JSON so the browser can draw it as a PNG picture without any
outside service (static/js/printdoc.js). One source of truth means the paper and the picture
always say the same thing.

A document looks like:
    {"store", "title", "subtitle", "filename", "meta": [(label, value)],
     "sections": [{"heading", "columns": [{"label", "width", "align", "box"}], "rows": [[cell]]}],
     "totals": [(label, value)], "note"}
A cell is text; a "\\n" in it starts a smaller second line (for example a size or pack).
"""

from decimal import Decimal

from django.template.defaultfilters import date as fmt_date
from django.template.defaultfilters import slugify
from django.utils import timezone

MAX_PICKING_ORDERS = 40


def money(value):
    return "" if value is None else f"₱{Decimal(value):,.2f}"


def today():
    return fmt_date(timezone.localtime(), "F j, Y")


def _col(label, width, align="left", box=False, key=""):
    return {"label": label, "width": width, "pct": round(width * 100, 2), "align": align, "box": box, "key": key}


def _cell(name, detail=""):
    return f"{name}\n{detail}" if detail else name


def _meta(pairs):
    return [(k, v) for k, v in pairs if v not in (None, "")]


def _prices_visible(order, for_owner):
    """Totals are only shown when no price on the order is hidden from the shopper."""
    return for_owner or all(i.price_shown for i in order.active_items)


# ---------------------------------------------------------------- one order


def order_doc(order, business, for_owner=False):
    items = order.active_items
    show_price = lambda i: for_owner or i.price_shown  # noqa: E731
    rows = []
    for i in items:
        rows.append([
            "",
            str(i.qty),
            _cell(i.name, "\n".join(filter(None, [i.detail, f"Product note: {i.shopper_note}" if i.shopper_note else ""]))),
            money(i.unit_price) if show_price(i) else "",
            money(i.line_total) if show_price(i) else "",
        ])
    section = {
        "heading": f"Items ({len(items)})",
        "columns": [_col("Done", 0.09, "center", box=True), _col("Qty", 0.09, "center"),
                    _col("Item", 0.46), _col("Price Each", 0.16, "right"), _col("Total", 0.20, "right")],
        "rows": rows,
    }
    totals = []
    if _prices_visible(order, for_owner):
        if order.items_total is not None:
            label = "Items Total" if order.all_priced else "Items Total (Priced Items Only)"
            totals.append((label, money(order.items_total)))
        if not order.is_pickup:
            if order.delivery_fee is None:
                totals.append(("Delivery Fee", "To be told"))
            else:
                totals.append(("Delivery Fee", money(order.delivery_fee) if order.delivery_fee else "Free"))
        if order.grand_total is not None:
            totals.append(("Total to Pay", money(order.grand_total)))
    where = "Pickup" if order.is_pickup else f"Deliver to: {order.address_line}"
    meta = _meta([
        ("Order Number", order.reference),
        ("Date", fmt_date(timezone.localtime(order.created_at), "F j, Y, g:i A")),
        ("Name", order.name),
        ("Phone", order.phone),
        ("Email", order.email),
        ("Status", order.status_label),
        ("How", f"{order.delivery_label}" + (f" ({order.estimate})" if order.estimate else "")),
        ("Where", where),
        ("Payment", order.payment_label),
    ])
    return {
        "store": business.name,
        "title": "Order Checklist",
        "subtitle": f"Order {order.reference}",
        "filename": f"order-{slugify(order.reference)}-checklist",
        "meta": meta,
        "sections": [section],
        "totals": totals,
        "note": "Tick each box as you check the item. Printed on " + today() + ".",
    }


# ---------------------------------------------------------------- several orders at once


def picking_doc(orders, business):
    """One list of everything to pick for several orders, with the same item added together."""
    lines = {}
    for order in orders:
        for i in order.active_items:
            key = (i.variant_id, i.name.casefold(), (i.detail or "").casefold(), i.shopper_note)
            detail = "\n".join(filter(None, [i.detail, f"Product note: {i.shopper_note}" if i.shopper_note else ""]))
            line = lines.setdefault(key, {"name": i.name, "detail": detail, "qty": 0, "orders": {}})
            line["qty"] += i.qty
            line["orders"][order.reference] = line["orders"].get(order.reference, 0) + i.qty
    ordered = sorted(lines.values(), key=lambda x: (x["name"].casefold(), x["detail"].casefold()))
    pick_rows = [[
        "", str(x["qty"]), _cell(x["name"], x["detail"]),
        ", ".join(f"{ref} ×{q}" for ref, q in x["orders"].items()),
    ] for x in ordered]
    pieces = sum(x["qty"] for x in ordered)
    order_rows = [[
        o.reference, o.name, o.phone, o.delivery_label, o.status_label,
    ] for o in orders]
    return {
        "store": business.name,
        "title": "Picking List",
        "subtitle": f"{len(orders)} order{'s' if len(orders) != 1 else ''} together",
        "filename": f"picking-list-{timezone.localtime():%Y%m%d}",
        "meta": _meta([("Date", today()), ("Orders", str(len(orders))),
                       ("Different Items", str(len(ordered))), ("Pieces in All", str(pieces))]),
        "sections": [
            {"heading": f"Items to Pick ({len(ordered)})",
             "columns": [_col("Done", 0.09, "center", box=True), _col("Qty", 0.09, "center"),
                         _col("Item", 0.46), _col("For Order", 0.36)],
             "rows": pick_rows},
            {"heading": "Orders in This List",
             "columns": [_col("Order", 0.20), _col("Shopper", 0.28), _col("Phone", 0.18),
                         _col("How", 0.20), _col("Status", 0.14)],
             "rows": order_rows},
        ],
        "totals": [],
        "note": "Tick each box as you pick the item. Printed on " + today() + ".",
    }


# ---------------------------------------------------------------- stock lists

KINDS = {
    "in": ("In Stock List", "Items you have now", False),
    "out": ("Out of Stock List", "Items to restock", True),
}


def size_text(v):
    """The Size or Pack text shown (and edited) for a variant."""
    size = v.label if v.label != "Standard" else ""
    if v.contents and v.contents not in size:
        size = f"{size} ({v.contents})" if size else v.contents
    return size


def price_text(v):
    """(pack price, per-piece price) as shown on the list; either is "" when not set."""
    return money(v.pack_price), (f"{money(v.piece_price)} each" if v.piece_price is not None else "")


def stock_doc(business, variants, kind):
    """variants: the matching Variant rows (with product and category loaded)."""
    title, subtitle, with_box = KINDS[kind]
    groups = {}
    for v in variants:
        cat = v.product.category
        groups.setdefault((cat.sort_order, cat.name.casefold(), cat.name), []).append(v)
    sections = []
    for (_o, _c, name), vs in sorted(groups.items()):
        vs.sort(key=lambda v: (v.product.name.casefold(), v.label.casefold()))
        cols = [_col("Item", 0.46, key="name"), _col("Size or Pack", 0.30, key="size"), _col("Price", 0.24, "right", key="price")]
        if with_box:
            cols = [_col("Restocked", 0.12, "center", box=True, key="box"), _col("Item", 0.38, key="name"),
                    _col("Size or Pack", 0.28, key="size"), _col("Price", 0.22, "right", key="price")]
        rows = []
        for v in vs:
            pack, piece = price_text(v)
            # price is left blank when the variant has none; "each" is the per-piece price when both are set
            price = _cell(pack, piece) if pack else (f"\n{piece}" if piece else "")
            rows.append((["" ] if with_box else []) + [v.product.name, size_text(v), price])
        sections.append({"heading": f"{name} ({len(vs)})", "columns": cols, "rows": rows, "vids": [v.pk for v in vs], "pids": [v.product_id for v in vs]})
    count = sum(len(s["rows"]) for s in sections)
    return {
        "store": business.name,
        "title": title,
        "subtitle": subtitle,
        "filename": f"{kind}-stock-list-{timezone.localtime():%Y%m%d}",
        "meta": _meta([("Date", today()), ("Items", str(count)), ("Categories", str(len(sections)))]),
        "sections": sections,
        "totals": [],
        "note": "",
    }


# ---------------------------------------------------------------- for the page

def page_context(doc, back_url, back_label):
    """Template context: rows paired with their column (so the HTML table needs no tricks), and
    the plain document as JSON for "Save as image"."""
    shown = []
    for section in doc["sections"]:
        trows = []
        for row in section["rows"]:
            cells = []
            for col, text in zip(section["columns"], row):
                main, _, sub = text.partition("\n")
                cells.append({"main": main, "sub": sub, "align": col["align"], "box": col["box"], "key": col.get("key", ""), "label": col["label"]})
            trows.append({"cells": cells, "vid": section["vids"][len(trows)] if section.get("vids") else None,
                          "pid": section["pids"][len(trows)] if section.get("pids") else None})
        shown.append(dict(section, trows=trows))
    return {"doc": dict(doc, sections=shown), "doc_json": doc, "back_url": back_url, "back_label": back_label}
