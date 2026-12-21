"""Stocks: the Low Quantity and Out of Stock lists, the stock switches, and the "To Buy" lists.

Every size or variant is at one of three levels: Normal Quantity, Low Quantity or Out of Stock.
A variant is on exactly one list (Low Quantity or Out of Stock) or on neither, so toggling it
moves it between the lists by itself.

Out of Stock uses the same two fields the storefront already reads (Variant.in_stock and
stock_qty), so marking an item out here is exactly what hides it from "In stock only", blocks it
in the cart and at checkout, and shows "Out of stock" on its product page. Low Quantity is only
a note for the owner (Variant.low_stock); shoppers still see the item as in stock.
"""

import json

from django.contrib import messages
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from catalog.importer import make_unique_slug
from catalog.models import Category, Product, ToBuyItem, ToBuyList, Variant
from orders import printdocs

from .permissions import owner_required
from .views import VARIANT_SORTS, filter_variants, list_context, my_categories, my_products, visible_variants

NEW_PRODUCTS_CATEGORY = "New Products"
LEVELS = (Variant.NORMAL, Variant.LOW, Variant.OUT)


def counts(request):
    variants = visible_variants(request)
    total = variants.count()
    out = variants.out_of_stock().count()
    low = variants.low_stock().count()
    return {"all": total, "in": total - out, "out": out, "low": low}


def apply_stock(variant, in_stock):
    """Mark one variant In Stock (Normal Quantity) or Out of Stock. Back in stock also clears a
    tracked quantity of 0, which would otherwise keep it sold out."""
    variant.set_stock_level(Variant.NORMAL if in_stock else Variant.OUT)


def _wants_json(request):
    return "application/json" in request.headers.get("Accept", "")


def _read_state(request):
    value = request.POST.get("in_stock")
    return {"1": True, "0": False}.get(value)


def _read_level(request):
    """normal / low / out from a form (or the older in_stock=1/0 switch)."""
    level = request.POST.get("level")
    if level in LEVELS:
        return level
    state = _read_state(request)
    return None if state is None else (Variant.NORMAL if state else Variant.OUT)


def _label(variant):
    return f"{variant.product.name} ({variant.label})" if variant.label != "Standard" else variant.product.name


def _back(request):
    nxt = request.POST.get("next", "")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        return redirect(nxt)
    return redirect("owner:products")


@owner_required
@require_POST
def stock_set(request, pk):
    variant = get_object_or_404(visible_variants(request), pk=pk)
    level = _read_level(request)
    if level is None:
        return HttpResponseBadRequest("Choose normal quantity, low quantity or out of stock.")
    variant.set_stock_level(level)
    message = f"Saved. {_label(variant)} is now {variant.stock_level_label}."
    if _wants_json(request):
        return JsonResponse({"ok": True, "id": variant.pk, "out": variant.is_out_of_stock,
                             "level": variant.stock_level, "message": message, "counts": counts(request)})
    messages.success(request, message)
    return _back(request)


@owner_required
@require_POST
def stock_set_product(request, pk):
    """Mark every size of one product at once."""
    product = get_object_or_404(my_products(request), pk=pk, is_active=True)
    level = _read_level(request)
    if level is None:
        return HttpResponseBadRequest("Choose normal quantity, low quantity or out of stock.")
    rows = list(visible_variants(request).filter(product=product))
    for v in rows:
        v.set_stock_level(level)
    word = dict(Variant.STOCK_LEVELS)[level]
    message = f"Saved. All {len(rows)} size{'s' if len(rows) != 1 else ''} of {product.name} are now {word}."
    if _wants_json(request):
        return JsonResponse({"ok": True, "message": message, "counts": counts(request),
                             "variants": [{"id": v.pk, "out": v.is_out_of_stock, "level": v.stock_level} for v in rows]})
    messages.success(request, message)
    return _back(request)


# ---------------------------------------------------------------- the Stocks page (two tabs)


def tab_variants(request, tab):
    """The variants on one list: Low Quantity or Out of Stock."""
    base = visible_variants(request)
    return base.out_of_stock() if tab == "out" else base.low_stock()


def my_lists(request):
    return ToBuyList.objects.filter(business=request.business)


@owner_required
def stocks(request, default_tab="low"):
    tab = request.GET.get("tab", default_tab)
    tab = tab if tab in ("low", "out", "checklist") else default_tab
    totals = counts(request)
    context = {
        "tab": tab,
        "low_count": totals["low"],
        "out_count": totals["out"],
        "open_lists": my_lists(request).filter(is_done=False).count(),
        "next_url": request.get_full_path(),
    }
    if tab == "checklist":
        lists = my_lists(request).prefetch_related("items")
        shown = []
        for lst in lists:
            items = list(lst.items.all())
            groups = []
            for it in items:
                if not groups or groups[-1]["name"] != it.section:
                    groups.append({"name": it.section, "items": []})
                groups[-1]["items"].append(it)
            shown.append({"list": lst, "groups": groups, "total": len(items),
                          "checked": sum(1 for it in items if it.is_checked)})
        context.update(lists=shown, focus=request.GET.get("open", ""))
        return render(request, "owner/stocks.html", context)
    queryset, _q, _category = filter_variants(request, tab_variants(request, tab))
    context.update(list_context(request, queryset, VARIANT_SORTS, "name"))
    context["shown_count"] = context["page"].paginator.count
    return render(request, "owner/stocks.html", context)


@owner_required
@require_POST
def stock_bulk(request):
    """Move several variants to one level at once (the checkboxes on the Stocks page)."""
    level = _read_level(request)
    if level is None:
        return HttpResponseBadRequest("Choose normal quantity, low quantity or out of stock.")
    tab = request.POST.get("tab")
    if request.POST.get("all_pages") == "1" and tab in ("low", "out"):
        rows = filter_variants(request, tab_variants(request, tab))[0]
    else:
        ids = [int(i) for i in request.POST.getlist("ids") if i.isdigit()]
        rows = visible_variants(request).filter(pk__in=ids)
    rows = list(rows)
    if not rows:
        messages.error(request, "Nothing was selected. Tick the boxes of the items you want to change first.")
        return _back(request)
    with transaction.atomic():
        for v in rows:
            v.set_stock_level(level)
    word = dict(Variant.STOCK_LEVELS)[level]
    messages.success(request, f"Saved. {len(rows)} item{'s' if len(rows) != 1 else ''} moved to {word}.")
    return _back(request)


# ---------------------------------------------------------------- To Buy lists

TO_BUY = {
    "low": ("To Buy: Low Quantity Stocks", "Items running low"),
    "out": ("To Buy: Out of Stock", "Items that have run out"),
    "both": ("To Buy: Low Quantity and Out of Stock", "Items running low and items that have run out"),
}
# name, width and height in millimetres
PAPERS = [
    ("letter", "Letter (8.5 x 11 in)", 215.9, 279.4),
    ("legal", "Legal (8.5 x 14 in)", 215.9, 355.6),
    ("long", "Long Bond / Folio (8.5 x 13 in)", 215.9, 330.2),
    ("a4", "A4 (210 x 297 mm)", 210, 297),
    ("a5", "A5 (148 x 210 mm)", 148, 210),
    ("a3", "A3 (297 x 420 mm)", 297, 420),
    ("half", "Half Letter (5.5 x 8.5 in)", 139.7, 215.9),
]


RANK = {"out": 2, "low": 1, "normal": 0}


def group_id(v):
    """One line on a To Buy list is one variant of a product (for example "RED"), however many
    ways of buying it there are ("1 DOZ", "1 BOX"). Those are Buy-as options, not variants."""
    return f"{v.product_id}:{v.variant_name}"


def to_buy_row(v, level):
    return {"id": group_id(v), "name": v.product.name, "size": v.variant_name, "level": level,
            "category": v.product.category.name}


def _group_rows(variants, level_of=None):
    """Collapse Buy-as options into one row per product variant. A group's level is its worst one."""
    groups = {}
    for v in variants:
        lv = level_of(v) if level_of else v.stock_level
        key = group_id(v)
        if key not in groups or RANK[lv] > RANK[groups[key]["level"]]:
            groups[key] = dict(to_buy_row(v, lv), sort=(v.product.category.sort_order,
                               v.product.category.name.casefold(), v.product.name.casefold(), v.variant_name.casefold()))
    return sorted(groups.values(), key=lambda r: r["sort"])


def _sorted_rows(variants, level):
    return [{k: v for k, v in r.items() if k != "sort"} for r in _group_rows(variants, lambda v: level)]


@owner_required
def to_buy(request, kind):
    """The editable preview of a To Buy list. Quantities are typed on the page; printing and the
    picture are made in the browser (static/js/tobuy.js)."""
    if kind not in TO_BUY:
        raise Http404
    base = visible_variants(request).select_related("product__category")
    sections = []
    if kind in ("out", "both"):
        sections.append({"key": "out", "heading": "Out of Stock", "rows": _sorted_rows(base.out_of_stock(), "out")})
    if kind in ("low", "both"):
        low_rows = _sorted_rows(base.low_stock(), "low")
        if sections:  # a product variant that has an Out of Stock option is listed once, as Out of Stock
            taken = {r["id"] for r in sections[0]["rows"]}
            low_rows = [r for r in low_rows if r["id"] not in taken]
        sections.append({"key": "low", "heading": "Low Quantity", "rows": low_rows})
    sections.append({"key": "added", "heading": "Added Items", "rows": []})  # filled in by the page
    title, subtitle = TO_BUY[kind]
    data = {
        "kind": kind, "store": request.business.name, "title": title, "subtitle": subtitle,
        "date": printdocs.today(),
        "papers": [{"key": k, "label": label, "w": w, "h": h} for k, label, w, h in PAPERS],
        "search_url": reverse("owner:to_buy_search"),
        "new_url": reverse("owner:to_buy_new"),
        "checklist_url": reverse("owner:checklist_create"),
        "filename": f"to-buy-{kind}",
    }
    return render(request, "print/to_buy.html", {
        "data": data, "kind": kind, "title": title, "subtitle": subtitle, "store": request.business.name,
        "back_url": reverse("owner:stocks") + ("?tab=out" if kind == "out" else "?tab=low"),
        "papers": data["papers"], "sections": sections, "date": data["date"],
        "count": sum(len(sec["rows"]) for sec in sections),
    })


def variant_json(v):
    row = to_buy_row(v, v.stock_level)
    row["level_label"] = v.stock_level_label
    return row


@owner_required
@require_GET
def to_buy_search(request):
    """Suggestions while typing in the "Add an item" box: your existing products and sizes."""
    q = request.GET.get("q", "").strip()[:100]
    if len(q) < 1:
        return JsonResponse({"results": []})
    rows = visible_variants(request)
    for word in q.split():
        rows = rows.filter(
            Q(product__name__icontains=word) | Q(product__brand__icontains=word)
            | Q(variant_name__icontains=word) | Q(pack_unit__icontains=word)
            | Q(contents__icontains=word) | Q(source_name__icontains=word)
        )
    rows = list(rows.order_by("product__name", "variant_name", "pack_unit")[:60])
    results = []
    for r in _group_rows(rows):
        r.pop("sort")
        r["level_label"] = dict(Variant.STOCK_LEVELS)[r["level"]]
        results.append(r)
    exact = visible_variants(request).filter(product__name__iexact=q).exists()
    return JsonResponse({"results": results[:12], "exact": exact})


@owner_required
@require_POST
def to_buy_new(request):
    """A name typed into the To Buy list that is not in the shop yet: make it a new product, marked
    Out of Stock (so it shows on the Out of Stock list) and flagged for review. A name that already
    exists is never created twice."""
    name = " ".join(request.POST.get("name", "").split())[:200]
    if not name:
        return JsonResponse({"ok": False, "message": "Please type the product name first."}, status=400)
    same = my_products(request).filter(name__iexact=name)
    active = list(same.filter(is_active=True))
    if active:
        variants = list(visible_variants(request).filter(product__in=active))
        return JsonResponse({
            "ok": False, "exists": True,
            "message": f"“{name}” is already in your products. Pick it from the suggestions instead.",
            "results": [variant_json(v) for v in {group_id(v): v for v in variants}.values()],
        })
    if same.exists():
        return JsonResponse({
            "ok": False, "exists": True, "removed": True,
            "message": f"“{name}” is in your Removed list. Restore it there instead of adding it again.",
            "results": [],
        })
    business = request.business
    with transaction.atomic():
        category = my_categories(request).filter(name=NEW_PRODUCTS_CATEGORY).first()
        if category is None:
            category = Category.objects.create(
                business=business, name=NEW_PRODUCTS_CATEGORY,
                slug=make_unique_slug(Category, NEW_PRODUCTS_CATEGORY, business=business),
                sort_order=9999,
            )
        product = Product.objects.create(
            business=business, category=category, name=name,
            slug=make_unique_slug(Product, name),
        )
        variant = Variant.objects.create(product=product, in_stock=False, needs_review=True)
    variant = visible_variants(request).get(pk=variant.pk)
    return JsonResponse({
        "ok": True, "created": True, "row": variant_json(variant),
        "message": f"“{name}” was added as a new product and is now on your Out of Stock list. "
                   "Add its price and picture later in Products.",
    })


@owner_required
def stock_in(request):
    """The old In Stock page (and its older address): the Products page shows In Stock now."""
    params = request.GET.copy()
    params.pop("page", None)
    params["stock"] = "in"
    return redirect(f"{reverse('owner:products')}?{params.urlencode()}")


@owner_required
def stock_out(request):
    """This old address goes to the Out of Stock tab of Stocks."""
    return redirect(reverse("owner:out_of_stock"))


@owner_required
def stock_list(request, kind):
    """The printable In stock / Out of stock list, grouped by category."""
    if kind not in printdocs.KINDS:
        raise Http404
    base = visible_variants(request).select_related("product__category")
    out = base.out_of_stock()
    rows = out if kind == "out" else base.exclude(pk__in=out.values("pk"))
    doc = printdocs.stock_doc(request.business, list(rows), kind)
    if kind == "in":
        back, label = reverse("owner:products") + "?stock=in", "Back to Products"
    else:
        back, label = reverse("owner:stocks") + "?tab=out", "Back to Stocks"
    ctx = printdocs.page_context(doc, back, label)
    return render(request, "print/doc.html", ctx)


# ---------------------------------------------------------------- saved checklists (the Checklist tab)

KIND_WORDS = {"low": "Low Quantity", "out": "Out of Stock", "both": "Low Quantity and Out of Stock"}


@owner_required
@require_POST
def checklist_create(request):
    """"Generate Checklist" on the To Buy page: save the list as it was previewed."""
    try:
        data = json.loads(request.body.decode("utf-8"))
        items = data["items"]
        assert isinstance(items, list)
    except (ValueError, KeyError, AssertionError):
        return JsonResponse({"ok": False, "message": "Sorry, that list could not be read."}, status=400)
    clean = []
    for it in items[:500]:
        if not isinstance(it, dict):
            continue
        name = " ".join(str(it.get("name", "")).split())[:200]
        if name:
            clean.append(ToBuyItem(
                section=str(it.get("section", ""))[:40], name=name,
                size=" ".join(str(it.get("size", "")).split())[:200],
                amount=" ".join(str(it.get("amount", "")).split())[:60], position=len(clean)))
    if not clean:
        return JsonResponse({"ok": False, "message": "There is nothing on this list to check off yet."}, status=400)
    kind = data.get("kind") if data.get("kind") in KIND_WORDS else "both"
    with transaction.atomic():
        lst = ToBuyList.objects.create(business=request.business, kind=kind)
        for it in clean:
            it.to_buy_list = lst
        ToBuyItem.objects.bulk_create(clean)
    url = f"{reverse('owner:stocks')}?tab=checklist&open={lst.pk}"
    return JsonResponse({"ok": True, "url": url, "name": lst.name, "count": len(clean)})


@owner_required
@require_POST
def checklist_item(request, pk):
    item = get_object_or_404(ToBuyItem, pk=pk, to_buy_list__business=request.business)
    if item.to_buy_list.is_done:
        return JsonResponse({"ok": False, "message": "This list is done. Mark it as Not Done first."}, status=409)
    item.is_checked = request.POST.get("checked") == "1"
    item.save(update_fields=["is_checked"])
    items = item.to_buy_list.items.all()
    return JsonResponse({"ok": True, "checked": items.filter(is_checked=True).count(), "total": items.count()})


@owner_required
@require_POST
def checklist_bulk(request):
    """Mark checklists done (or not done), or delete them. Never touches stock."""
    action = request.POST.get("action")
    ids = [int(i) for i in request.POST.getlist("ids") if i.isdigit()]
    rows = my_lists(request).filter(pk__in=ids)
    n = rows.count()
    if action not in ("done", "undone", "delete") or not n:
        messages.error(request, "Nothing was selected. Tick the box of each checklist first.")
        return _back(request)
    word = f"{n} checklist{'s' if n != 1 else ''}"
    if action == "delete":
        rows.delete()
        messages.success(request, f"Deleted {word}.")
    else:
        rows.update(is_done=action == "done", done_at=timezone.now() if action == "done" else None)
        messages.success(request, f"Marked {word} as {'done' if action == 'done' else 'not done'}.")
    return _back(request)
