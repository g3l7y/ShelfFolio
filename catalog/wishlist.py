"""A shopper's wishlist.

Only logged-in shoppers have one (stored in the database as WishlistItem). A guest who taps a heart
is sent to log in or sign up; the product they tapped is remembered in the session just long enough
to be saved once they are in (see complete_pending, called from shoppers.login).
"""

from .models import Product, WishlistItem

PENDING_KEY = "wishlist_pending"


def customer_of(request):
    """The shopper logged in at the current store (set by the storefront decorator), or None."""
    return getattr(request, "customer", None)


def saved_ids(request, business):
    customer = customer_of(request)
    if not customer:
        return set()
    return set(
        customer.wishlist_items.filter(product__business=business).values_list(
            "product_id", flat=True
        )
    )


def toggle(request, business, product):
    """Save the product, or remove it if already saved. Returns True when it is now saved.

    Only for logged-in shoppers; callers must check first.
    """
    customer = customer_of(request)
    if not customer:
        raise PermissionError("A shopper account is needed to use the wishlist.")
    item, created = WishlistItem.objects.get_or_create(customer=customer, product=product)
    if not created:
        item.delete()
    return created


def products(request, business):
    """Saved products still on sale, newest first."""
    from .selectors import storefront_products

    customer = customer_of(request)
    if not customer:
        return []
    ids = saved_ids(request, business)
    if not ids:
        return []
    found = {p.pk: p for p in storefront_products(business).filter(pk__in=ids)}
    order = list(
        customer.wishlist_items.filter(product_id__in=ids).values_list("product_id", flat=True)
    )
    return [found[i] for i in order if i in found]


def remember_pending(request, business, product):
    """A guest asked to save this product: keep it so it is saved right after they log in."""
    request.session[PENDING_KEY] = {"business": business.pk, "product": product.pk}


def complete_pending(request, customer):
    """After login or sign-up, save the product the shopper tapped before they were logged in."""
    pending = request.session.pop(PENDING_KEY, None)
    if not pending or pending.get("business") != customer.business_id:
        return False
    product = Product.objects.filter(
        pk=pending.get("product"), is_active=True, business=customer.business
    ).first()
    if product is None:
        return False
    WishlistItem.objects.get_or_create(customer=customer, product=product)
    return True
