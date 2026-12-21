from decimal import Decimal, InvalidOperation
from functools import wraps

from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Count, F, Q
from django.http import Http404, HttpResponse, HttpResponsePermanentRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from . import shoppers
from .cart import PACK, PIECE, can_sell
from .models import Business, Category, Product, ProductRedirect, Variant
from .selectors import SORTS, search_products, storefront_products

PAGE_SIZE = 24


# Pages a shopper may still open while their profile is incomplete.
_PROFILE_OPEN = {"customer_complete", "customer_logout"}


def _profile_guard(request, business):
    """A logged-in shopper with missing details must finish the set-up pop-up first."""
    customer = request.customer
    match = getattr(request, "resolver_match", None)
    if customer is None or customer.profile_complete or match is None:
        return None
    if match.url_name in _PROFILE_OPEN:
        return None
    from django.shortcuts import redirect
    from django.urls import reverse

    return redirect(reverse("storefront:customer_complete", args=[business.slug]))


def storefront(view):
    """Finds the business for this page and hides it until it is published.

    Every storefront lives at /shelffolio/<slug>/... The owner can preview their own
    storefront before publishing.
    """

    @wraps(view)
    def wrapper(request, *args, business_slug, **kwargs):
        business = get_object_or_404(Business, slug=business_slug)
        is_preview = False
        if not business.is_published:
            user = request.user
            if not (user.is_authenticated and business.owner_id == user.pk):
                raise Http404("This storefront is not published.")
            is_preview = True
        request.business = business
        request.customer = shoppers.current(request, business)  # shoppers: this store only
        request.sf_preview = is_preview
        guard = _profile_guard(request, business)
        if guard is not None:
            return guard
        response = view(request, business, *args, **kwargs)
        if is_preview:
            response["Cache-Control"] = "no-store"
        return response

    return wrapper


@storefront
def home(request, business):
    featured = (
        storefront_products(business)
        .filter(price_from__isnull=False, n_available__gt=0)
        .order_by("?")[:8]
    )
    categories = Category.objects.filter(business=business).annotate(
        n_products=Count("products", filter=Q(products__is_active=True))
    )
    return render(request, "shop/home.html", {"featured": featured, "categories": categories})


@storefront
def product_list(request, business, slug=None):
    """Shop page, category page and search results: one view, one set of filters."""
    category = get_object_or_404(Category, business=business, slug=slug) if slug else None
    products = storefront_products(business)
    # Categories and brands are multi-select: repeated ?category=a&category=b / ?brand=X&brand=Y.
    picked_categories = [c for c in request.GET.getlist("category") if c]
    selected_categories = picked_categories or ([category.slug] if category else [])
    if selected_categories:
        products = products.filter(category__slug__in=selected_categories)

    selected_brands = [b for b in request.GET.getlist("brand") if b]
    if selected_brands:
        products = products.filter(brand__in=selected_brands)

    query = request.GET.get("q", "").strip()[:100]
    used_fuzzy = False
    if query:
        products, used_fuzzy = search_products(products, query, business=business)

    in_stock_only = request.GET.get("in_stock") == "1"
    if in_stock_only:
        products = products.filter(n_available__gt=0)

    show_price_filter = business.show_pack_price
    price_min = parse_price(request.GET.get("price_min")) if show_price_filter else None
    price_max = parse_price(request.GET.get("price_max")) if show_price_filter else None
    if price_min is not None:
        products = products.filter(price_from__gte=price_min)
    if price_max is not None:
        products = products.filter(price_from__lte=price_max)

    sort = request.GET.get("sort", "name")
    if sort not in SORTS:
        sort = "name"
    products = products.order_by(*SORTS[sort][1])

    page = Paginator(products, PAGE_SIZE).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)

    context = {
        "category": category,
        "categories": Category.objects.filter(business=business),
        "selected_categories": selected_categories,
        "brands": brand_choices(business, selected_categories),
        "selected_brands": selected_brands,
        "page": page,
        "query": query,
        "used_fuzzy": used_fuzzy,
        "in_stock_only": in_stock_only,
        "show_price_filter": show_price_filter,
        "price_min": request.GET.get("price_min", "") if price_min is not None else "",
        "price_max": request.GET.get("price_max", "") if price_max is not None else "",
        "has_filters": bool(
            selected_brands or query or in_stock_only or price_min is not None or price_max is not None
            or picked_categories
        ),
        "list_url_name": "category" if category else "shop",
        "sort": sort,
        "sorts": [(key, label) for key, (label, _) in SORTS.items()],
        "querystring": params.urlencode(),
    }
    # HTMX asks for just the results area; normal visits get the whole page.
    template = "shop/_results.html" if request.headers.get("HX-Request") else "shop/list.html"
    return render(request, template, context)


def parse_price(value):
    """A non-negative price typed in a filter box, or None when empty or not a number."""
    try:
        number = Decimal((value or "").strip().replace(",", ""))
    except InvalidOperation:
        return None
    return number if number.is_finite() and 0 <= number < Decimal("100000000") else None


def brand_choices(business, category_slugs):
    qs = (
        Product.objects.filter(business=business, is_active=True)
        .exclude(brand__isnull=True)
        .exclude(brand="")
    )
    if category_slugs:
        qs = qs.filter(category__slug__in=category_slugs)
    return list(qs.order_by("brand").values_list("brand", flat=True).distinct())


@storefront
def product_detail(request, business, slug):
    if not Product.objects.filter(business=business, slug=slug).exists():
        # an old address of a product that was merged into another one
        moved = ProductRedirect.objects.filter(
            old_slug=slug, product__business=business, product__is_active=True
        ).select_related("product").first()
        if moved:
            return redirect(
                "storefront:product_detail", permanent=True,
                business_slug=business.slug, slug=moved.product.slug,
            )
    product = get_object_or_404(
        Product.objects.select_related("category"), business=business, slug=slug, is_active=True
    )
    variants = list(
        product.variants.filter(is_active=True).order_by(
            F("pack_price").asc(nulls_last=True), "pack_unit", "contents"
        )
    )
    if not variants:
        raise Http404("This product has no variants.")
    default = next((v for v in variants if v.has_price and not v.is_out_of_stock), None)
    default = default or next((v for v in variants if not v.is_out_of_stock), variants[0])
    related = (
        storefront_products(business)
        .filter(category=product.category)
        .exclude(pk=product.pk)
        .order_by("?")[:4]
    )
    groups = []
    for v in variants:
        name = v.variant_name or ""
        g = next((x for x in groups if x["name"] == name), None)
        if g is None:
            g = {"name": name, "all_out": True}
            groups.append(g)
        g["all_out"] = g["all_out"] and v.is_out_of_stock
    show_pack = product.option("show_pack_price", business)
    show_piece = settings.SHOW_PIECE_PRICE and product.option("show_retail_price", business)
    return render(
        request,
        "shop/detail.html",
        {
            "P_SHOW_PACK": show_pack,
            "P_SHOW_PIECE": show_piece,
            "P_SELL_PACK": product.option("sell_pack", business),
            "P_SELL_RETAIL": product.option("sell_retail", business),
            "product": product,
            "variants": variants,
            "default_variant": default,
            "all_out": all(v.is_out_of_stock for v in variants),
            "has_variant_names": any(v.variant_name for v in variants),
            "groups": groups,
            "default_group": default.variant_name or "",
            "related": related,
            # customer-safe data for the price panel (never includes internal notes)
            "variant_data": {
                str(v.pk): {
                    "n": n,
                    "group": v.variant_name or "",
                    "unit": (v.pack_unit or v.contents or "Standard")
                    + (f" ({v.contents})" if v.pack_unit and v.contents else ""),
                    "label": v.label + (f" ({v.contents})" if v.pack_unit and v.contents else ""),
                    # prices the owner hides never reach the page
                    "pack": Variant.format_money(v.pack_price) if show_pack else "",
                    "piece": (
                        Variant.format_money(v.piece_price) if show_piece else ""
                    ),
                    "pack_set": v.pack_price is not None,
                    "piece_set": v.piece_price is not None,
                    "can_pack": can_sell(business, v, PACK),
                    "can_piece": can_sell(business, v, PIECE),
                    "out": v.is_out_of_stock,
                    # None when the size has no picture of its own: the page keeps the product's
                    "img": v.image.url if v.image else None,
                }
                for n, v in enumerate(variants)
            },
        },
    )


# ---------------------------------------------------------------- old root addresses


def legacy_redirect(name):
    """Old links such as /shop/ or /product/<slug>/ now live under the original store's link.

    GET/HEAD get a permanent redirect; a POST (for example an old cart form) is re-sent
    to the new address unchanged (308), so nothing is lost.
    """

    def view(request, **kwargs):
        target = reverse(f"storefront:{name}", kwargs={"business_slug": settings.DEFAULT_BUSINESS_SLUG, **kwargs})
        if request.META.get("QUERY_STRING"):
            target = f"{target}?{request.META['QUERY_STRING']}"
        if request.method in ("GET", "HEAD"):
            return HttpResponsePermanentRedirect(target)
        response = HttpResponse(status=308)
        response["Location"] = target
        return response

    return view
