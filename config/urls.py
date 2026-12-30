from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path, re_path, reverse_lazy
from django.views.static import serve as serve_media
from django.views.generic import RedirectView

from catalog import cart_views, customer_views, psgc_views, views, wishlist_views
from orders import views as order_views

# Pages of one storefront. They live under /shelffolio/<business-slug>/.
storefront_patterns = [
    path("", views.home, name="home"),
    path("shop/", views.product_list, name="shop"),
    path("category/<slug:slug>/", views.product_list, name="category"),
    path("product/<slug:slug>/", views.product_detail, name="product_detail"),
    path("cart/", cart_views.cart_view, name="cart"),
    path("cart/add/", cart_views.cart_add, name="cart_add"),
    path("cart/update/", cart_views.cart_update, name="cart_update"),
    path("cart/remove-selected/", cart_views.cart_remove_selected, name="cart_remove_selected"),
    path("checkout/", order_views.checkout, name="checkout"),
    path("contact/", order_views.contact, name="contact"),
    path("orders/", order_views.my_orders, name="my_orders"),
    path("orders/track/", order_views.order_track, name="order_track"),
    path("order/<str:token>/", order_views.order_detail, name="order_detail"),
    path("order/<str:token>/checklist/", order_views.order_print, name="order_print"),
    path("order/<str:token>/add/", order_views.order_add, name="order_add"),
    path("order-item-suggest/", order_views.item_suggest, name="item_suggest"),
    path("order/<str:token>/confirm/", order_views.order_confirm, name="order_confirm"),
    path("order/<str:token>/received/", order_views.order_received, name="order_received"),
    path("order/<str:token>/refund/", order_views.order_refund, name="order_refund"),
    path("order/<str:token>/extra-payment/", order_views.order_extra_payment, name="order_extra_payment"),
    path("order/<str:token>/cancel/", order_views.order_cancel, name="order_cancel"),
    path("wishlist/", wishlist_views.wishlist_view, name="wishlist"),
    path("wishlist/toggle/", wishlist_views.wishlist_toggle, name="wishlist_toggle"),
    path("notifications/read/", wishlist_views.notifications_read, name="notifications_read"),
    path("account/", customer_views.customer_account, name="customer_account"),
    path("account/credentials/", customer_views.customer_credentials, name="customer_credentials"),
    path("account/preferences/", customer_views.customer_preferences, name="customer_preferences"),
    path("account/forgot/", customer_views.customer_forgot, name="customer_forgot"),
    path("account/login/", customer_views.customer_login, name="customer_login"),
    path("account/signup/", customer_views.customer_signup, name="customer_signup"),
    path("account/logout/", customer_views.customer_logout, name="customer_logout"),
    path("account/google/", customer_views.google_start, name="google_start"),
    path("account/complete/", customer_views.customer_complete, name="customer_complete"),
    path("account/social/", customer_views.customer_social, name="customer_social"),
    path("order/<str:token>/reorder/", order_views.order_reorder, name="order_reorder"),
]

# Addresses used before ShelfFolio became the main site, when the original store (Emel James
# Store) was served at the root. They now forward to that store's own link.
legacy_patterns = [
    path("shop/", views.legacy_redirect("shop")),
    path("category/<slug:slug>/", views.legacy_redirect("category")),
    path("product/<slug:slug>/", views.legacy_redirect("product_detail")),
    path("cart/", views.legacy_redirect("cart")),
    path("cart/add/", views.legacy_redirect("cart_add")),
    path("cart/update/", views.legacy_redirect("cart_update")),
    path("checkout/", views.legacy_redirect("checkout")),
    path("account/", views.legacy_redirect("customer_account")),
    path("account/login/", views.legacy_redirect("customer_login")),
    path("account/signup/", views.legacy_redirect("customer_signup")),
    path("account/logout/", views.legacy_redirect("customer_logout")),
    path("account/google/", views.legacy_redirect("google_start")),
]

urlpatterns = [
    # ShelfFolio is the main site: its home page is "/", sign-up is "/signup/".
    path("", include("accounts.urls")),
    # Google sign-in (django-allauth). Its own login/signup pages are replaced by ours.
    path("accounts/login/", RedirectView.as_view(url=reverse_lazy("owner:login"))),
    path("accounts/signup/", RedirectView.as_view(url=reverse_lazy("accounts:signup"))),
    path("accounts/", include("allauth.urls")),
    path("owner/", include("dashboard.urls")),
    # Address dropdown lists (province, city, barangay), read from files bundled with the site.
    path("psgc/provinces/", psgc_views.provinces, name="psgc_provinces"),
    path("psgc/cities/", psgc_views.cities, name="psgc_cities"),
    path("psgc/barangays/", psgc_views.barangays, name="psgc_barangays"),
    # Old ShelfFolio addresses, kept working. These come before the business pattern so
    # "signup" and "google" can never be read as a business link.
    path("shelffolio/", RedirectView.as_view(pattern_name="accounts:landing", permanent=True)),
    path("shelffolio/signup/", RedirectView.as_view(pattern_name="accounts:signup", permanent=True)),
    path("shelffolio/google/", RedirectView.as_view(pattern_name="accounts:google", permanent=True, query_string=True)),
    # Every business storefront lives under its own link.
    path(
        "shelffolio/<slug:business_slug>/",
        include((storefront_patterns, "storefront"), namespace="storefront"),
    ),
    *legacy_patterns,
]

if settings.DEBUG:  # in development Django serves uploaded pictures itself
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
else:
    # In production there is no separate file server, so Django serves the uploaded pictures
    # from MEDIA_ROOT. This is fine for a small shop; move to cloud storage if traffic grows.
    urlpatterns += [
        re_path(
            r"^%s(?P<path>.*)$" % settings.MEDIA_URL.lstrip("/"),
            serve_media,
            {"document_root": settings.MEDIA_ROOT},
        )
    ]
