import csv
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.views import LoginView
from config.pagination import paginate_list
from django.db import transaction
from django.db.models import Count, F, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from catalog.images import (
    CARD_RATIO,
    clean_crop,
    crop_settings,
    original_name,
    recrop_product_image,
    recrop_variant_group,
)
from catalog.models import Business, Category, ImportRun, Product, Variant
from catalog.selectors import name_match
from catalog.storefront_templates import is_valid_template, template_choices

from .forms import (
    OwnerLoginForm,
    PriceForm,
    ProductForm,
    VariantGroupFormSet,
    make_variant_formset,
)
from .permissions import owner_required



# Every query in the owner area goes through these three, so one business can never see or
# change another business's data.
def my_products(request):
    return Product.objects.filter(business=request.business)


def my_variants(request):
    return Variant.objects.filter(product__business=request.business)


def my_categories(request):
    return Category.objects.filter(business=request.business)


class OwnerLoginView(LoginView):
    template_name = "owner/login.html"
    authentication_form = OwnerLoginForm
    redirect_authenticated_user = True

    def get_success_url(self):
        """First login of an older account: ask for the missing email / contact number."""
        business = Business.objects.filter(owner=self.request.user).first()
        if business and not (business.email and business.contact_number) and not self.request.POST.get("next"):
            return reverse("owner:account_details")
        return super().get_success_url()

    @classmethod
    def as_view(cls, **initkwargs):
        return never_cache(super().as_view(**initkwargs))


# ---------------------------------------------------------------- helpers


def paginate(request, queryset):
    page = paginate_list(request, queryset)
    params = request.GET.copy()
    params.pop("page", None)
    return page, params.urlencode()


def pick_sort(request, sorts, default):
    key = request.GET.get("sort", default)
    key = key if key in sorts else default
    return key, sorts[key][1]


VARIANT_SORTS = {
    "name": ("Product A to Z", ["product__name", "pack_unit", "contents"]),
    "price_asc": ("Price low to high", [F("pack_price").asc(nulls_last=True), "product__name"]),
    "price_desc": ("Price high to low", [F("pack_price").desc(nulls_last=True), "product__name"]),
    "changed": ("Recently Changed", ["-updated_at"]),
}
PRODUCT_SORTS = {
    "name": ("Name A to Z", ["name"]),
    "name_desc": ("Name Z to A", ["-name"]),
    "changed": ("Recently Changed", ["-updated_at"]),
    "category": ("Category", ["category__sort_order", "name"]),
}


def filter_variants(request, queryset):
    q = request.GET.get("q", "").strip()[:100]
    for word in q.split():
        queryset = queryset.filter(
            Q(product__name__icontains=word)
            | Q(product__brand__icontains=word)
            | Q(source_name__icontains=word)
            | Q(variant_name__icontains=word)
            | Q(pack_unit__icontains=word)
            | Q(contents__icontains=word)
        )
    category = request.GET.get("category", "")
    if category:
        queryset = queryset.filter(product__category__slug=category)
    return queryset, q, category


def brand_options(request):
    qs = my_products(request).filter(is_active=True).exclude(brand__isnull=True).exclude(brand="")
    category = request.GET.get("category", "")
    if category:
        qs = qs.filter(category__slug=category)
    return list(qs.order_by("brand").values_list("brand", flat=True).distinct())


def list_context(request, queryset, sorts, default_sort, **extra):
    sort_key, ordering = pick_sort(request, sorts, default_sort)
    page, querystring = paginate(request, queryset.order_by(*ordering))
    context = {
        "page": page,
        "querystring": querystring,
        "q": request.GET.get("q", ""),
        "selected_category": request.GET.get("category", ""),
        "selected_brand": request.GET.get("brand", ""),
        "brands": brand_options(request) if extra.pop("show_brand", False) else [],
        "categories": my_categories(request),
        "sort": sort_key,
        "sorts": [(k, v[0]) for k, v in sorts.items()],
    }
    context.update(extra)
    return context


def counts_oob(request, count):
    """HTMX answer for 'row done': empty row, plus the new count in the heading."""
    return HttpResponse(f'<span id="count" hx-swap-oob="true">{count}</span>')


def wants_htmx(request):
    return bool(request.headers.get("HX-Request"))


def wants_json(request):
    """The Products page saves in place by asking for JSON; plain form posts get a redirect."""
    return "application/json" in request.headers.get("Accept", "")


def safe_next(request, default):
    """A 'next' address on this site (never another site), else the default."""
    nxt = request.GET.get("next") or request.POST.get("next") or ""
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        return nxt
    return default


def visible_variants(request):
    return my_variants(request).visible().select_related("product", "product__category")


# ---------------------------------------------------------------- dashboard


@owner_required
def dashboard(request):
    v = my_variants(request).visible()
    stats = {
        "products": my_products(request).filter(is_active=True).count(),
        "variants": v.count(),
        "out_of_stock": v.out_of_stock().count(),
        "low_stock": v.low_stock().count(),
        "no_price": v.no_price().count(),
        "needs_review": v.filter(needs_review=True).count(),
        "no_picture": my_products(request).filter(is_active=True, image="").count(),
        "removed": my_products(request).filter(is_active=False).count()
        + my_variants(request).filter(is_active=False, product__is_active=True).count(),
    }
    return render(
        request,
        "owner/dashboard.html",
        {
            "stats": stats,
            "storefront_url": storefront_url(request),
            "last_import": ImportRun.objects.filter(business=request.business).first(),
            "recent": recently_changed(request)[:5],
        },
    )


def recently_changed(request):
    """Variants edited after they were created (not just imported)."""
    return (
        my_variants(request).filter(updated_at__gt=F("created_at") + timedelta(seconds=5))
        .select_related("product")
        .order_by("-updated_at")
    )


@owner_required
def recent(request):
    page, querystring = paginate(request, recently_changed(request))
    return render(request, "owner/recent.html", {"page": page, "querystring": querystring})


# ---------------------------------------------------------------- products


@owner_required
def product_add(request):
    form = ProductForm(
        request.POST or None, request.FILES or None, business=request.business
    )
    if request.method == "POST" and form.is_valid():
        product = form.save()
        messages.success(request, "Product added. Now add its variants and prices below.")
        return redirect("owner:product_edit", pk=product.pk)
    return render(request, "owner/product_form.html", {"form": form, "product": None})


def variant_group_initial(product):
    """One entry per variant (rows sharing a variant name): its per-piece price and picture."""
    groups = {}
    for v in product.variants.filter(is_active=True).order_by("variant_name", "pk"):
        g = groups.setdefault(
            v.variant_name, {"orig_name": v.variant_name, "piece_price": None, "variant": v}
        )
        if g["piece_price"] is None and v.piece_price is not None:
            g["piece_price"] = v.piece_price
        if not g["variant"].image and v.image:
            g["variant"] = v
    return list(groups.values())


@owner_required
def product_edit(request, pk):
    product = get_object_or_404(my_products(request), pk=pk)
    variants = product.variants.filter(is_active=True).order_by(
        "variant_name", F("pack_price").asc(nulls_last=True), "pack_unit", "contents"
    )
    form = ProductForm(
        request.POST or None, request.FILES or None, instance=product, business=request.business
    )
    initial = variant_group_initial(product)
    # one blank "add a Buy as option" row for each variant, plus one for a brand-new variant
    names = [g["orig_name"] for g in initial]
    formset = make_variant_formset(len(names) + 1)(
        request.POST or None,
        request.FILES or None,
        instance=product,
        queryset=variants,
        initial=[{"variant_name": n} for n in names] + [{}],
    )
    has_groups = request.method != "POST" or "groups-TOTAL_FORMS" in request.POST
    groups = VariantGroupFormSet(
        request.POST if request.method == "POST" and has_groups else None,
        request.FILES or None,
        initial=[{k: g[k] for k in ("orig_name", "piece_price")} for g in initial],
        prefix="groups",
    )
    group_forms = list(zip(groups.forms, [g["variant"] for g in initial], strict=False))
    # Buy as: each variant's saved options, a slot to add one more, then the "new variant" rows
    saved, extras = {}, []
    for f in formset.forms:
        if f.instance.pk:
            saved.setdefault(f.instance.variant_name, []).append(f)
        else:
            extras.append(f)
    sections, new_rows = [], []
    for gf, v in group_forms:
        name = gf.initial.get("orig_name", "")
        add = next((f for f in extras if (f["variant_name"].value() or "") == name), None)
        if add is not None:
            extras.remove(add)
        sections.append({"gf": gf, "variant": v, "rows": saved.pop(name, []), "add": add})
    new_rows = extras
    groups_ok = groups.is_valid() if request.method == "POST" and has_groups else True
    if request.method == "POST" and form.is_valid() and formset.is_valid() and groups_ok:
        form.save()
        formset.save()
        if request.method == "POST" and has_groups:
            for g in groups.forms:
                g.apply(product)
        messages.success(request, "Saved.")
        return redirect("owner:product_edit", pk=product.pk)
    return render(
        request,
        "owner/product_form.html",
        {
            "form": form,
            "formset": formset,
            "product": product,
            "groups": groups,
            "group_forms": group_forms,
            "sections": sections,
            "new_rows": new_rows,
            "collapse": sum(len(x["rows"]) for x in sections) > 4,
            "variant_names": sorted({g["orig_name"] for g in initial if g["orig_name"]}),
        },
    )


def crop_page(request, field, title, back, action):
    """Shared 'adjust the crop' page: a preview of the card with position and zoom controls."""
    if request.method == "POST":
        x, y, zoom = clean_crop(
            request.POST.get("x"), request.POST.get("y"), request.POST.get("zoom")
        )
        action(x, y, zoom)
        messages.success(request, "Picture crop saved.")
        return redirect(back)
    x, y, zoom = crop_settings(field)
    source = open_source_url(field)
    return render(
        request,
        "owner/crop.html",
        {
            "title": title,
            "back": back,
            "source_url": source,
            "ratio_w": CARD_RATIO[0],
            "ratio_h": CARD_RATIO[1],
            "x": x,
            "y": y,
            "zoom": zoom,
        },
    )


def open_source_url(field):
    path = original_name(field.name)
    return field.storage.url(path if field.storage.exists(path) else field.name)


@owner_required
def product_crop(request, pk):
    product = get_object_or_404(my_products(request), pk=pk)
    back = safe_next(request, reverse("owner:product_edit", args=[product.pk]))
    if not product.image:
        messages.error(request, "This product has no picture to adjust yet. Upload one first.")
        return redirect(back)
    return crop_page(
        request,
        product.image,
        f"Adjust the picture of {product.name}",
        back,
        lambda x, y, zoom: recrop_product_image(product, x, y, zoom),
    )


@owner_required
def variant_crop(request, pk):
    variant = get_object_or_404(my_variants(request), pk=pk, is_active=True)
    back = safe_next(request, reverse("owner:product_edit", args=[variant.product_id]))
    rows = list(
        variant.product.variants.filter(is_active=True, variant_name=variant.variant_name)
    )
    with_image = next((r for r in rows if r.image), None)
    if with_image is None:
        messages.error(request, "This variant has no picture of its own to adjust.")
        return redirect(back)
    return crop_page(
        request,
        with_image.image,
        f"Adjust the picture of {variant.product.name} ({variant.label})",
        back,
        lambda x, y, zoom: recrop_variant_group(rows, x, y, zoom),
    )


def confirm_page(request, title, message, action_label, cancel_url, danger=True):
    return render(
        request,
        "owner/confirm.html",
        {
            "title": title,
            "message": message,
            "action_label": action_label,
            "cancel_url": cancel_url,
            "danger": danger,
        },
    )


@owner_required
def product_remove(request, pk):
    product = get_object_or_404(my_products(request), pk=pk, is_active=True)
    if request.method == "POST":
        product.soft_remove()
        note = f"'{product.name}' was hidden from the shop. You can restore it from the Removed list."
        if wants_json(request):
            return JsonResponse({"ok": True, "message": note})
        messages.success(request, note)
        return redirect("owner:products")
    return confirm_page(
        request,
        f"Remove '{product.name}'?",
        "It will be hidden from the shop but kept in the Removed list, where you can restore it.",
        "Remove product",
        reverse("owner:product_edit", args=[pk]),
    )


@owner_required
@require_POST
def product_restore(request, pk):
    product = get_object_or_404(my_products(request), pk=pk, is_active=False)
    product.restore()
    messages.success(request, f"'{product.name}' is back in the shop.")
    return redirect("owner:removed")


@owner_required
def product_delete(request, pk):
    # must be removed first
    product = get_object_or_404(my_products(request), pk=pk, is_active=False)
    if request.method == "POST":
        name = product.name
        product.delete()
        messages.success(request, f"'{name}' was permanently deleted.")
        return redirect("owner:removed")
    n = product.variants.count()
    return confirm_page(
        request,
        f"Permanently delete '{product.name}'?",
        f"This also deletes its {n} variant(s) and cannot be undone.",
        "Delete forever",
        reverse("owner:removed"),
    )


# ---------------------------------------------------------------- variants


@owner_required
def variant_remove(request, pk):
    variant = get_object_or_404(my_variants(request), pk=pk, is_active=True)
    back = safe_next(request, reverse("owner:product_edit", args=[variant.product_id]))
    if request.method == "POST":
        variant.is_active = False
        variant.removed_at = timezone.now()
        variant.save()
        if wants_json(request):
            return JsonResponse({"ok": True, "message": "Option removed. You can restore it from the Removed list."})
        messages.success(request, "Variant removed (it is in the Removed list).")
        return redirect(back)
    return confirm_page(
        request,
        f"Remove variant '{variant.label}' of '{variant.product.name}'?",
        "It will be hidden from the shop but you can restore it from the Removed list.",
        "Remove variant",
        back,
    )


@owner_required
@require_POST
def variant_restore(request, pk):
    variant = get_object_or_404(my_variants(request), pk=pk, is_active=False)
    variant.is_active = True
    variant.removed_at = None
    variant.save()
    messages.success(request, "Variant restored.")
    return redirect("owner:removed")


@owner_required
def variant_delete(request, pk):
    variant = get_object_or_404(my_variants(request), pk=pk, is_active=False)
    if request.method == "POST":
        variant.delete()
        messages.success(request, "Variant permanently deleted.")
        return redirect("owner:removed")
    return confirm_page(
        request,
        f"Permanently delete variant '{variant.label}' of '{variant.product.name}'?",
        "This cannot be undone.",
        "Delete forever",
        reverse("owner:removed"),
    )


# ---------------------------------------------------------------- work lists


def variant_page(request, template, queryset, **extra):
    queryset, q, category = filter_variants(request, queryset)
    return render(
        request, template, list_context(request, queryset, VARIANT_SORTS, "name", **extra)
    )


@owner_required
def no_price(request):
    return variant_page(request, "owner/no_price.html", visible_variants(request).no_price())


@owner_required
@require_POST
def save_price(request, pk):
    variant = get_object_or_404(my_variants(request), pk=pk, is_active=True)
    form = PriceForm(request.POST)
    if not form.is_valid():
        message = "Enter a pack price, a per-piece price, or both (above 0, for example 45.50)."
        if wants_htmx(request):
            return HttpResponse(message, status=422)
        messages.error(request, message)
        return redirect("owner:no_price")
    if form.cleaned_data["pack_price"] is not None:
        variant.pack_price = form.cleaned_data["pack_price"]
    if form.cleaned_data["piece_price"] is not None:
        variant.piece_price = form.cleaned_data["piece_price"]
    variant.save()
    if wants_htmx(request):
        return counts_oob(request, visible_variants(request).no_price().count())
    messages.success(request, f"Price saved for {variant.product.name}.")
    return redirect("owner:no_price")


@owner_required
def needs_review(request):
    return variant_page(
        request, "owner/needs_review.html", visible_variants(request).filter(needs_review=True)
    )


@owner_required
@require_POST
def review_done(request, pk):
    variant = get_object_or_404(my_variants(request), pk=pk, is_active=True)
    variant.needs_review = False
    variant.save()
    if wants_htmx(request):
        return counts_oob(request, visible_variants(request).filter(needs_review=True).count())
    messages.success(request, "Marked as reviewed.")
    return redirect("owner:needs_review")


@owner_required
def no_picture(request):
    products = (
        my_products(request).filter(is_active=True, image="")
        .select_related("category")
        .annotate(n_variants=Count("variants", filter=Q(variants__is_active=True)))
    )
    q = request.GET.get("q", "").strip()[:100]
    for word in q.split():
        products = products.filter(name_match(word))
    category = request.GET.get("category", "")
    if category:
        products = products.filter(category__slug=category)
    return render(
        request, "owner/no_picture.html", list_context(request, products, PRODUCT_SORTS, "name")
    )


@owner_required
def removed(request):
    products = my_products(request).filter(is_active=False).select_related("category")
    variants = my_variants(request).filter(is_active=False, product__is_active=True).select_related(
        "product"
    )
    q = request.GET.get("q", "").strip()[:100]
    for word in q.split():
        products = products.filter(name__icontains=word)
        variants = variants.filter(product__name__icontains=word)
    return render(
        request,
        "owner/removed.html",
        {"products": paginate_list(request, products.order_by("-removed_at", "-pk"), param="products_page"),
         "variants": paginate_list(request, variants.order_by("-updated_at", "-pk"), param="variants_page"), "q": q},
    )


@owner_required
@require_POST
def removed_bulk(request):
    """Restore or permanently delete removed products and variants."""
    action = request.POST.get("action")
    # A row's own button names just that row; the bar's buttons act on every ticked box.
    one = request.POST.get("one", "")
    if one:
        action, kind, pk = (one.split(":") + ["", ""])[:3]
        p_ids = [pk] if kind == "p" else []
        v_ids = [pk] if kind == "v" else []
    else:
        p_ids, v_ids = request.POST.getlist("p"), request.POST.getlist("v")
    p_ids = [int(i) for i in p_ids if i.isdigit()]
    v_ids = [int(i) for i in v_ids if i.isdigit()]
    products = my_products(request).filter(pk__in=p_ids, is_active=False)
    variants = my_variants(request).filter(pk__in=v_ids, is_active=False, product__is_active=True)
    n_p, n_v = products.count(), variants.count()
    if action not in ("restore", "delete") or not (n_p or n_v):
        messages.error(request, "Nothing was selected. Tick the box of each item first.")
        return redirect("owner:removed")
    words = []
    if n_p:
        words.append(f"{n_p} product{'s' if n_p != 1 else ''}")
    if n_v:
        words.append(f"{n_v} variant{'s' if n_v != 1 else ''}")
    words = " and ".join(words)
    if action == "delete" and request.POST.get("confirmed") != "yes":
        hidden = [("action", "delete")] + [("p", i) for i in p_ids] + [("v", i) for i in v_ids] + [("confirmed", "yes")]
        return render(request, "owner/confirm.html", {
            "title": f"Permanently delete {words}?", "message": "This cannot be undone.", "hidden": hidden,
            "action_label": "Delete Forever", "cancel_url": reverse("owner:removed"), "danger": True})
    with transaction.atomic():
        if action == "restore":
            for v in variants:
                v.is_active, v.removed_at = True, None
                v.save()
            for p in products:
                p.restore()
        else:
            for v in variants:
                v.delete()
            for p in products:
                p.delete()
    messages.success(request, f"Restored {words}." if action == "restore" else f"Permanently deleted {words}.")
    return redirect("owner:removed")


# ---------------------------------------------------------------- export & report


def safe_cell(value):
    """Stops spreadsheet programs from running text that starts with = + - @ as a formula."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


@owner_required
def export_csv(request):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    stamp = timezone.localtime().strftime("%Y%m%d_%H%M")
    response["Content-Disposition"] = f'attachment; filename="catalog_backup_{stamp}.csv"'
    response.write("﻿")  # lets Excel read the file as UTF-8
    writer = csv.writer(response)
    writer.writerow(
        [
            "category", "product", "brand", "pack_unit", "contents", "pieces_per_pack",
            "pack_price", "piece_price", "in_stock", "stock_qty", "needs_review",
            "variant_active", "product_active", "internal_note",
        ]
    )  # fmt: skip
    rows = my_variants(request).select_related("product", "product__category").order_by(
        "product__category__sort_order", "product__name", "pack_unit", "contents"
    )
    for v in rows.iterator():
        writer.writerow(
            [
                safe_cell(v.product.category.name),
                safe_cell(v.product.name),
                safe_cell(v.product.brand),
                safe_cell(v.pack_unit),
                safe_cell(v.contents),
                v.pieces_per_pack if v.pieces_per_pack is not None else "",
                v.pack_price if v.pack_price is not None else "",
                v.piece_price if v.piece_price is not None else "",
                "yes" if v.in_stock else "no",
                v.stock_qty if v.stock_qty is not None else "",
                "yes" if v.needs_review else "no",
                "yes" if v.is_active else "no",
                "yes" if v.product.is_active else "no",
                safe_cell(v.internal_note),
            ]
        )
    return response


@owner_required
def import_report(request):
    run = ImportRun.objects.filter(business=request.business).first()
    warnings = run.warnings.splitlines() if run else []
    return render(request, "owner/import_report.html", {"run": run, "warnings": warnings})


# ---------------------------------------------------------------- template & publish


def storefront_url(request):
    """Full link to this business's storefront. It always contains 'shelffolio'."""
    return request.build_absolute_uri(reverse("storefront:home", args=[request.business.slug]))


@owner_required
def publish(request):
    business = request.business
    can_publish = my_variants(request).visible().exists()
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "template":
            choice = request.POST.get("template", "")
            if is_valid_template(choice):
                business.template = choice
                business.save(update_fields=["template"])
                messages.success(request, "Template saved.")
            else:
                messages.error(request, "Please pick one of the templates shown.")
        elif action == "publish":
            if can_publish:
                business.publish()
                messages.success(request, "Your storefront is live. Share the link below.")
            else:
                messages.error(request, "Add at least one product with a variant before publishing.")
        elif action == "unpublish":
            business.unpublish()
            messages.success(request, "Your storefront is hidden. Publish again any time.")
        return redirect("owner:publish")
    return render(
        request,
        "owner/publish.html",
        {
            "templates": template_choices(),
            "can_publish": can_publish,
            "storefront_url": storefront_url(request),
        },
    )
