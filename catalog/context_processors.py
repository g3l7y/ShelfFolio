from django.conf import settings

from . import wishlist
from .models import Category
from .storefront_templates import STOREFRONT_TEMPLATES


def shop(request):
    """Makes the current business and shop options available in every template."""
    business = getattr(request, "business", None)
    theme = STOREFRONT_TEMPLATES.get(business.template if business else "", {})
    show_pack = business.show_pack_price if business else True
    show_retail = business.show_retail_price if business else True
    cart = request.session.get("cart", {}).get(business.slug, {}) if business else {}
    wished = wishlist.saved_ids(request, business) if business else set()
    customer = wishlist.customer_of(request)
    unread = recent = 0
    if business and customer:
        unread = customer.notifications.filter(is_read=False).count()
        recent = list(customer.notifications.all()[:6])
    show_social = False
    if business and customer and request.session.get("shopper_social_prompt") == customer.pk:
        # shown once, on the page the shopper lands on after signing up
        request.session.pop("shopper_social_prompt", None)
        show_social = True
    return {
        "show_social_prompt": show_social,
        "wishlist_ids": wished,
        "wishlist_count": len(wished),
        "notifications": recent or [],
        "unread_count": unread,
        "SHOW_PACK_PRICE": show_pack,
        "SELL_PACK": business.sell_pack if business else True,
        "SELL_RETAIL": business.sell_retail if business else True,
        "cart_count": sum(int(q) for q in cart.values() if isinstance(q, int)),
        "customer": customer if business else None,
        "business": business,
        "SHOP_NAME": business.name if business else settings.PLATFORM_NAME,
        "PLATFORM_NAME": settings.PLATFORM_NAME,
        "SHOW_PIECE_PRICE": settings.SHOW_PIECE_PRICE and show_retail,
        "OPEN_HOURS": settings.OPEN_HOURS if business and business.is_default else "",
        "theme_dark": theme.get("dark", False),
        "nav_categories": Category.objects.filter(business=business) if business else Category.objects.none(),
    }
