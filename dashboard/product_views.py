"""The Products page.

Every product on the list opens in place (an accordion row) and can be edited without leaving the
page: details, picture, variants, Buy-as options, prices, review flags and stock. The list itself
is light (one query, no pictures or forms per product); the editor for a product is fetched only
when its row is opened, so the page stays fast with hundreds of products.

Saves are small POSTs, one per part, that answer with the re-drawn part as JSON. Without
JavaScript every form is a normal form that redirects back to the page with the product open.
All cleaning and saving reuses the forms in forms.py; stock reuses stock_views.
"""

import re
from collections import OrderedDict

from django.contrib import messages
from django.db.models import Count, F, Max, Min, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from catalog.images import crop_settings, open_source, set_variant_image
from catalog.selectors import name_match

from .forms import (
    ProductPictureForm,
    ProductQuickForm,
    VariantAddForm,
    VariantGroupQuickForm,
    VariantQuickForm,
    group_key,
)
from .permissions import owner_required
from .views import PRODUCT_SORTS, list_context, my_products, my_variants, wants_json

STOCK_FILTERS = [("", "All"), ("in", "In Stock"), ("low", "Low Quantity"), ("out", "Out of Stock")]
ADD_PREFIX = re.compile(r"^(new|add[0-9a-f]{1,8})$")

ACTIVE = Q(variants__is_active=True)
OUT = ACTIVE & (Q(variants__in_stock=False) | Q(variants__stock_qty__lte=0))
LOW = ACTIVE & Q(variants__low_stock=True, variants__in_stock=True) & ~Q(variants__stock_qty__lte=0)


# ---------------------------------------------------------------- the list


def annotated_products(request):
    """Active products with the figures the list shows, in one query."""
    return (
        my_products(request)
        .filter(is_active=True)
        .select_related("category")
        .annotate(
            n_variants=Count("variants", filter=ACTIVE),
            n_out=Count("variants", filter=OUT),
            n_low=Count("variants", filter=LOW),
            n_review=Count("variants", filter=ACTIVE & Q(variants__needs_review=True)),
            n_noprice=Count("variants", filter=ACTIVE & Q(variants__pack_price__isnull=True)),
            price_min=Min("variants__pack_price", filter=ACTIVE),
            price_max=Max("variants__pack_price", filter=ACTIVE),
        )
    )


def decorate(product):
    """In Stock, Out of Stock or Mixed (some sizes out), worked out from the counts."""
    if not product.n_variants:
        product.stock_state = "none"
    elif product.n_out == 0:
        product.stock_state = "in"
    elif product.n_out >= product.n_variants:
        product.stock_state = "out"
    else:
        product.stock_state = "mixed"
    return product


def open_url(product):
    return f"{reverse('owner:products')}?open={product.pk}#pp-{product.pk}"


@owner_required
def product_list(request):
    products = annotated_products(request)
    q = request.GET.get("q", "").strip()[:100]
    for word in q.split():
        products = products.filter(name_match(word))
    category = request.GET.get("category", "")
    if category:
        products = products.filter(category__slug=category)
    if request.GET.get("brand"):
        products = products.filter(brand=request.GET["brand"])
    stock = request.GET.get("stock", "")
    if stock == "in":  # at least one size is in stock
        products = products.filter(n_variants__gt=F("n_out"))
    elif stock == "out":  # at least one size has run out
        products = products.filter(n_out__gt=0)
    elif stock == "low":  # at least one size is running low
        products = products.filter(n_low__gt=0)
    else:
        stock = ""
    context = list_context(
        request, products, PRODUCT_SORTS, "name",
        show_brand=True, show_stock=True, selected_stock=stock, stock_filters=STOCK_FILTERS,
    )
    page = context["page"]
    page.object_list = [decorate(p) for p in page.object_list]
    params = request.GET.copy()
    params.pop("page", None)
    params.pop("open", None)
    context["querystring"] = params.urlencode()
    # Without JavaScript (or from a link), ?open=<id> shows that product already open.
    context["open_pk"] = None
    wanted = request.GET.get("open", "")
    if wanted.isdigit():
        shown = next((p for p in page.object_list if p.pk == int(wanted)), None)
        if shown is not None:
            context["open_pk"] = shown.pk
            context["open_panel_html"] = render_to_string(
                "owner/_product_panel.html", panel_context(request, shown), request=request
            )
    return render(request, "owner/product_list.html", context)


@owner_required
@require_GET
def product_row(request, pk):
    """The list row of one product, re-drawn (after something about it changed)."""
    return JsonResponse({"row": render_row(request, pk)})


def render_row(request, pk):
    product = decorate(get_object_or_404(annotated_products(request), pk=pk))
    return render_to_string("owner/_product_row.html", {"p": product}, request=request).strip()


# ---------------------------------------------------------------- the editor of one product


def details_form(request, product, data=None):
    return ProductQuickForm(
        data, instance=product, business=request.business, auto_id=f"pp{product.pk}d_%s"
    )


def picture_form(product, data=None, files=None):
    return ProductPictureForm(data, files, product=product, auto_id=f"pp{product.pk}p_%s")


def option_form(variant, data=None):
    return VariantQuickForm(
        data, instance=variant, product=variant.product, prefix=f"v{variant.pk}",
        auto_id=f"pp{variant.product_id}_%s",
    )


def add_form(product, prefix, data=None, name=""):
    return VariantAddForm(
        data, product=product, prefix=prefix, initial={"variant_name": name},
        auto_id=f"pp{product.pk}_%s",
    )


def group_form(product, name, data=None, files=None, piece=None):
    return VariantGroupQuickForm(
        data, files, product=product, auto_id=f"g{product.pk}{group_key(name)}_%s",
        initial={"orig_name": name, "variant_name": name, "piece_price": piece},
    )


def panel_context(request, product, bound=None, fb=None):
    """Everything the editor of one product shows. `bound` swaps in forms that failed to save
    (so their errors and typed values show); `fb` is the saved / error message for one part."""
    bound = bound or {}
    rows = list(
        product.variants.filter(is_active=True).order_by(
            "variant_name", F("pack_price").asc(nulls_last=True), "pack_unit", "contents"
        )
    )
    grouped = OrderedDict()
    for v in rows:
        grouped.setdefault(v.variant_name, []).append(v)
    groups = []
    for name, members in grouped.items():
        key = group_key(name)
        piece = next((m.piece_price for m in members if m.piece_price is not None), None)
        groups.append({
            "name": name,
            "key": key,
            "shown": next((m for m in members if m.image), members[0]),
            "has_image": any(m.image for m in members),
            "form": bound.get(("grp", name)) or group_form(product, name, piece=piece),
            "rows": [
                {"v": m, "form": bound.get(("opt", m.pk)) or option_form(m)} for m in members
            ],
            "add": bound.get(("add", f"add{key}")) or add_form(product, f"add{key}", name=name),
        })
    return {
        "product": product,
        "details": bound.get("details") or details_form(request, product),
        "picture": bound.get("picture") or picture_form(product),
        "groups": groups,
        "new_variant": bound.get(("add", "new")) or add_form(product, "new"),
        "variant_names": [g["name"] for g in groups if g["name"]],
        "n_review": sum(1 for v in rows if v.needs_review),
        "n_options": len(rows),
        "next_url": open_url(product),
        "fb": fb,
    }


def get_product(request, pk):
    return get_object_or_404(my_products(request), pk=pk, is_active=True)


@owner_required
@require_GET
def product_panel(request, pk):
    product = get_product(request, pk)
    return render(request, "owner/_product_panel.html", panel_context(request, product))


def part(request, template, context, target):
    html = render_to_string(template, context, request=request).strip()
    return {"target": target, "html": html}


def answer(request, product, ok, message, parts=()):
    """JSON for the page's script, or (without JavaScript) a message and back to the list."""
    if wants_json(request):
        data = {"ok": ok, "message": message, "parts": list(parts)}
        if ok:
            data["row"] = render_row(request, product.pk)
        return JsonResponse(data, status=200 if ok else 422)
    (messages.success if ok else messages.error)(request, message)
    return redirect(open_url(product))


def first_error(form):
    for field, errors in form.errors.items():
        label = form.fields[field].label if field in form.fields else ""
        text = errors[0]
        return f"{label}: {text}" if label else text
    return "Please check the form."


NOT_SAVED = "Not saved. Please fix the message shown below and press Save again."


@owner_required
@require_POST
def panel_details(request, pk):
    product = get_product(request, pk)
    form = details_form(request, product, request.POST)
    if form.is_valid():
        product = form.save()
        fb = {"section": "details", "kind": "ok", "text": "Saved. The product details are updated."}
        context = panel_context(request, product, fb=fb)
        ok, message = True, fb["text"]
    else:
        fb = {"section": "details", "kind": "bad", "text": NOT_SAVED}
        context = panel_context(request, product, bound={"details": form}, fb=fb)
        ok, message = False, first_error(form)
    return answer(request, product, ok, message,
                  [part(request, "owner/_pp_details.html", context, f"pp{pk}-details")])


@owner_required
@require_POST
def panel_picture(request, pk):
    product = get_product(request, pk)
    form = picture_form(product, request.POST, request.FILES)
    if form.is_valid():
        form.save()
        product.refresh_from_db()
        fb = {"section": "pictures", "kind": "ok", "text": "Saved. The picture is updated."}
        context = panel_context(request, product, fb=fb)
        ok, message = True, "Saved. The picture is updated."
    else:
        fb = {"section": "pictures", "kind": "bad", "text": NOT_SAVED}
        context = panel_context(request, product, bound={"picture": form}, fb=fb)
        ok, message = False, first_error(form)
    return answer(request, product, ok, message,
                  [part(request, "owner/_pp_pictures.html", context, f"pp{pk}-pictures")])


@owner_required
@require_POST
def panel_option(request, pk):
    """Save one Buy-as option (name, contents, price, review flag, note)."""
    variant = get_object_or_404(my_variants(request), pk=pk, is_active=True)
    product = variant.product
    form = option_form(variant, request.POST)
    if form.is_valid():
        form.save()
        variant.refresh_from_db()
        fb = {"section": "opt", "ref": variant.pk, "kind": "ok", "text": "Saved."}
        context = panel_context(request, product, fb=fb)
        ok, message = True, "Saved. The option is updated."
    else:
        fb = {"section": "opt", "ref": variant.pk, "kind": "bad", "text": NOT_SAVED}
        context = panel_context(request, product, bound={("opt", variant.pk): form}, fb=fb)
        ok, message = False, first_error(form)
    row = next(r for g in context["groups"] for r in g["rows"] if r["v"].pk == variant.pk)
    return answer(
        request, product, ok, message,
        [part(request, "owner/_pp_option.html", dict(context, row=row), f"pp-opt-{variant.pk}")],
    )


def inherit_variant_settings(new):
    """A new option of an existing variant shares its per-piece price and picture."""
    siblings = list(
        new.product.variants.filter(is_active=True, variant_name=new.variant_name).exclude(pk=new.pk)
    )
    piece = next((s.piece_price for s in siblings if s.piece_price is not None), None)
    if piece is not None:
        new.piece_price = piece
        new.save(update_fields=["piece_price", "updated_at"])
    source = next((s for s in siblings if s.image), None)
    if source is not None:
        try:
            x, y, zoom = crop_settings(source.image)
            set_variant_image(new, open_source(source.image), x, y, zoom)
        except (OSError, ValueError):
            pass  # the new option simply uses the product picture


@owner_required
@require_POST
def panel_add(request, pk):
    """Add an option to a variant, or a whole new variant with its first option."""
    product = get_product(request, pk)
    prefix = request.POST.get("which", "")
    if not ADD_PREFIX.match(prefix):
        raise Http404
    form = add_form(product, prefix, request.POST)
    if form.is_valid():
        new = form.save()
        inherit_variant_settings(new)
        label = "variant" if prefix == "new" else "option"
        fb = {"section": "variants", "kind": "ok", "text": f"Saved. The new {label} was added."}
        context = panel_context(request, product, fb=fb)
        ok, message = True, fb["text"]
    else:
        fb = {"section": "add", "ref": prefix, "kind": "bad", "text": NOT_SAVED}
        context = panel_context(request, product, bound={("add", prefix): form}, fb=fb)
        context["open_add"] = prefix
        ok, message = False, first_error(form)
    return answer(request, product, ok, message,
                  [part(request, "owner/_pp_variants.html", context, f"pp{pk}-variants")])


@owner_required
@require_POST
def panel_group(request, pk):
    """Save a whole variant: its name, per-piece price and picture."""
    product = get_product(request, pk)
    name = request.POST.get("orig_name", "")
    if not product.variants.filter(is_active=True, variant_name=name).exists():
        raise Http404
    form = group_form(product, name, request.POST, request.FILES)
    if form.is_valid():
        form.apply(product)
        new_name = form.cleaned_data.get("orig_name", name)
        fb = {"section": "grp", "ref": new_name, "kind": "ok", "text": "Saved."}
        context = panel_context(request, product, fb=fb)
        group = next(g for g in context["groups"] if g["name"] == new_name)
        if new_name != name:  # renamed: the whole variant is drawn again under its new name
            parts = [part(request, "owner/_pp_group.html", dict(context, g=group),
                          f"pp{pk}-grp-{group_key(name)}")]
        else:
            parts = [part(request, "owner/_pp_group_form.html", dict(context, g=group),
                          f"pp{pk}-gf-{group['key']}")]
        ok, message = True, "Saved. The variant is updated."
    else:
        fb = {"section": "grp", "ref": name, "kind": "bad", "text": NOT_SAVED}
        context = panel_context(request, product, bound={("grp", name): form}, fb=fb)
        group = next(g for g in context["groups"] if g["name"] == name)
        parts = [part(request, "owner/_pp_group_form.html", dict(context, g=group),
                      f"pp{pk}-gf-{group['key']}")]
        ok, message = False, first_error(form)
    return answer(request, product, ok, message, parts)


@owner_required
@require_POST
def panel_reviewed(request, pk):
    """Clear the 'Needs review' flag on every option of the product."""
    product = get_product(request, pk)
    changed = my_variants(request).filter(
        product=product, is_active=True, needs_review=True
    ).update(needs_review=False, updated_at=timezone.now())
    fb = {"section": "variants", "kind": "ok",
          "text": f"Saved. {changed} option{'s' if changed != 1 else ''} marked as reviewed."}
    context = panel_context(request, product, fb=fb)
    return answer(request, product, True, fb["text"],
                  [part(request, "owner/_pp_variants.html", context, f"pp{pk}-variants")])
