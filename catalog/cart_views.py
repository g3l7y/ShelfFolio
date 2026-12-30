from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import cart
from .models import Variant
from .templatetags.shop_tags import sf_reverse
from .views import storefront


def parse_qty(value, default=1):
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return default


@storefront
@require_POST
def cart_add(request, business):
    variant = get_object_or_404(
        Variant.objects.select_related("product"), pk=parse_qty(request.POST.get("variant"), 0),
        product__business=business,
    )
    mode = request.POST.get("mode", "")
    qty = parse_qty(request.POST.get("qty"), 0)
    back = sf_reverse(request, "product_detail", variant.product.slug)
    if qty < 1:
        messages.error(request, "Please enter a quantity of 1 or more.")
        return redirect(back)
    if not cart.can_sell(business, variant, mode):
        messages.error(request, "Sorry, this item can't be bought that way right now.")
        return redirect(back)
    note = request.POST.get("item_note", "").strip()
    if len(note) > cart.MAX_ITEM_NOTE:
        messages.error(request, "Product notes must be 1,000 characters or fewer.")
        return redirect(back)
    cart.add(request.session, business, variant, mode, qty, note)
    if request.POST.get("buy_now"):
        return redirect(sf_reverse(request, "checkout"))
    messages.success(request, f"Added {variant.product.name} to your cart.")
    return redirect(sf_reverse(request, "cart") if request.POST.get("go_cart") else back)


@storefront
def cart_view(request, business):
    lines = cart.items(request.session, business, include_unavailable=True)
    buyable = [line for line in lines if line["available"]]
    return render(
        request, "shop/cart.html",
        {"lines": lines, "total": cart.totals(buyable), "buyable_count": sum(l["qty"] for l in buyable),
         "has_unavailable": len(buyable) != len(lines)},
    )


@storefront
@require_POST
def cart_update(request, business):
    key = request.POST.get("key", "")
    if request.POST.get("remove"):
        cart.set_qty(request.session, business, key, 0)
    else:
        cart.set_qty(request.session, business, key, parse_qty(request.POST.get("qty"), 1))
        new_key = request.POST.get("option", "")
        if new_key and new_key != ":".join(key.split(":")[:2]) and not cart.change_option(
            request.session, business, key, new_key
        ):
            messages.error(request, "Sorry, that option can't be bought right now.")
    return redirect(sf_reverse(request, "cart"))


@storefront
@require_POST
def cart_remove_selected(request, business):
    keys = request.POST.getlist("keys")
    if keys:
        cart.remove_many(request.session, business, keys)
        messages.success(request, "Removed the selected items from your cart.")
    return redirect(sf_reverse(request, "cart"))
