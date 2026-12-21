from urllib.parse import quote

from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from . import wishlist
from .models import Product
from .templatetags.shop_tags import sf_reverse
from .views import storefront


def _back(request, fallback):
    target = request.POST.get("next") or ""
    ok = url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    return target if ok and target.startswith("/") else fallback


def _login_url(request, why, next_url):
    return f"{sf_reverse(request, 'customer_login')}?next={quote(next_url)}&why={why}"


@storefront
@require_POST
def wishlist_toggle(request, business):
    product = get_object_or_404(Product, pk=request.POST.get("product") or 0, business=business, is_active=True)
    if not wishlist.customer_of(request):
        # Guests cannot save: remember the product, send them to log in, and save it once they are in.
        wishlist.remember_pending(request, business, product)
        login_url = _login_url(request, "wishlist", _back(request, sf_reverse(request, "home")))
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            return JsonResponse({"login_required": True, "login_url": login_url}, status=401)
        return redirect(login_url)
    saved = wishlist.toggle(request, business, product)
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return JsonResponse({"saved": saved, "count": len(wishlist.saved_ids(request, business))})
    return redirect(_back(request, sf_reverse(request, "wishlist")))


@storefront
@never_cache
def wishlist_view(request, business):
    if not wishlist.customer_of(request):
        return redirect(_login_url(request, "wishlist", request.path))
    return render(request, "shop/wishlist.html", {"items": wishlist.products(request, business)})


@storefront
@require_POST
def notifications_read(request, business):
    customer = wishlist.customer_of(request)
    if not customer:
        return redirect(_login_url(request, "notifications", _back(request, sf_reverse(request, "home"))))
    customer.notifications.filter(is_read=False).update(is_read=True)
    return redirect(_back(request, sf_reverse(request, "home")))
