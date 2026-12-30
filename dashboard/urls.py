from django.contrib.auth.views import LogoutView
from django.urls import path
from django.views.generic import RedirectView

from accounts import forgot_views as fv
from accounts import settings_views as av
from orders import owner_views as ov

from . import category_views, product_views, stock_views, views

app_name = "owner"

urlpatterns = [
    path("login/", views.OwnerLoginView.as_view(), name="login"),
    path("forgot/", fv.owner_forgot, name="forgot"),
    path("logout/", LogoutView.as_view(), name="logout"),  # POST only
    path("", views.dashboard, name="dashboard"),
    path("products/", product_views.product_list, name="products"),
    path("products/<int:pk>/panel/", product_views.product_panel, name="product_panel"),
    path("products/<int:pk>/row/", product_views.product_row, name="product_row"),
    path("products/<int:pk>/panel/details/", product_views.panel_details, name="panel_details"),
    path("products/<int:pk>/panel/picture/", product_views.panel_picture, name="panel_picture"),
    path("products/<int:pk>/panel/variants/add/", product_views.panel_add, name="panel_add"),
    path("products/<int:pk>/panel/variants/group/", product_views.panel_group, name="panel_group"),
    path("products/<int:pk>/panel/variants/reviewed/", product_views.panel_reviewed, name="panel_reviewed"),
    path("variants/<int:pk>/panel/", product_views.panel_option, name="panel_option"),
    path("products/add/", views.product_add, name="product_add"),
    path("categories/", category_views.category_list, name="categories"),
    path("categories/<int:pk>/rename/", category_views.category_rename, name="category_rename"),
    path("categories/<int:pk>/move/", category_views.category_move, name="category_move"),
    path("categories/<int:pk>/delete/", category_views.category_delete, name="category_delete"),
    path("products/<int:pk>/edit/", views.product_edit, name="product_edit"),
    path("products/<int:pk>/remove/", views.product_remove, name="product_remove"),
    path("products/<int:pk>/restore/", views.product_restore, name="product_restore"),
    path("products/<int:pk>/delete/", views.product_delete, name="product_delete"),
    path("products/<int:pk>/crop/", views.product_crop, name="product_crop"),
    path("variants/<int:pk>/crop/", views.variant_crop, name="variant_crop"),
    path("variants/<int:pk>/remove/", views.variant_remove, name="variant_remove"),
    path("variants/<int:pk>/restore/", views.variant_restore, name="variant_restore"),
    path("variants/<int:pk>/delete/", views.variant_delete, name="variant_delete"),
    path("stock/", stock_views.stock_in, name="stock"),  # old addresses go to Products (In Stock)
    path("stock/in/", stock_views.stock_in, name="stock_in"),
    path("stock/out/", stock_views.stock_out, name="stock_out"),
    path("stock/variant/<int:pk>/", stock_views.stock_set, name="stock_set"),
    path("stock/product/<int:pk>/", stock_views.stock_set_product, name="stock_set_product"),
    path("stock/list/save/", stock_views.stock_list_save, name="stock_list_save"),
    path("stock/list/add/", stock_views.stock_list_add, name="stock_list_add"),
    path("stock/list/remove/", stock_views.stock_list_remove, name="stock_list_remove"),
    path("stock/list/<str:kind>/", stock_views.stock_list, name="stock_list"),
    # Stocks (was "Out of Stock"): two tabs, Low Quantity Stocks and Out of Stock.
    path("stocks/", stock_views.stocks, {"default_tab": "low"}, name="stocks"),
    path("out-of-stock/", stock_views.stocks, {"default_tab": "out"}, name="out_of_stock"),
    path("stocks/bulk/", stock_views.stock_bulk, name="stock_bulk"),
    path("stocks/checklists/new/", stock_views.checklist_create, name="checklist_create"),
    path("stocks/checklists/bulk/", stock_views.checklist_bulk, name="checklist_bulk"),
    path("stocks/checklists/item/<int:pk>/", stock_views.checklist_item, name="checklist_item"),
    path("stocks/to-buy/search/", stock_views.to_buy_search, name="to_buy_search"),
    path("stocks/to-buy/new/", stock_views.to_buy_new, name="to_buy_new"),
    path("stocks/to-buy/<str:kind>/", stock_views.to_buy, name="to_buy"),
    path("no-price/", views.no_price, name="no_price"),
    path("no-price/<int:pk>/save/", views.save_price, name="save_price"),
    path("needs-review/", views.needs_review, name="needs_review"),
    path("needs-review/<int:pk>/done/", views.review_done, name="review_done"),
    path("no-picture/", views.no_picture, name="no_picture"),
    path("removed/", views.removed, name="removed"),
    path("removed/bulk/", views.removed_bulk, name="removed_bulk"),
    path("recent/", views.recent, name="recent"),
    path("export.csv", views.export_csv, name="export_csv"),
    # Account section (Account Details, Account Credentials, Preferences). Owner-only, separate from shoppers.
    path("account/", av.account_details, name="account_details"),
    path("account/credentials/", av.account_credentials, name="account_credentials"),
    path("account/preferences/", av.account_preferences, name="account_preferences"),
    path("account/preferences/test-email/", ov.test_email, name="test_email"),
    # The old Order Settings and Prices & Selling pages now live in Preferences.
    path("order-settings/", RedirectView.as_view(pattern_name="owner:account_preferences"), name="order_settings"),
    path("shop-options/", RedirectView.as_view(pattern_name="owner:account_preferences"), name="shop_options"),
    path("publish/", views.publish, name="publish"),
    path("orders/", ov.order_list, name="orders"),
    path("orders/<int:pk>/", ov.order_detail, name="order_detail"),
    path("orders/picking/", ov.orders_picking, name="orders_picking"),
    path("orders/<int:pk>/print/", ov.order_print, name="order_print"),
    path("orders/<int:pk>/status/", ov.order_status, name="order_status"),
    path("orders/<int:pk>/checklist/", ov.order_checklist, name="order_checklist"),
    path("orders/<int:pk>/add-item/", ov.order_add_item, name="order_add_item"),
    path("orders/item-suggest/", ov.item_suggest, name="item_suggest"),
    path("orders/<int:pk>/items/<int:item_pk>/price/", ov.order_item_price, name="order_item_price"),
    path("orders/<int:pk>/items/<int:item_pk>/remove/", ov.order_remove_item, name="order_remove_item"),
    path("orders/<int:pk>/request-confirmation/", ov.order_request_confirmation, name="order_request_confirmation"),
    path("orders/<int:pk>/message/", ov.order_message, name="order_message"),
    path("orders/<int:pk>/problem/", ov.order_problem, name="order_problem"),
    # Inbox = messages from shoppers. Notifications = real events (new orders, shopper actions).
    path("inbox/", ov.message_list, name="messages"),
    path("inbox/<int:pk>/read/", ov.message_read, name="message_read"),
    path("messages/", RedirectView.as_view(pattern_name="owner:messages"), name="messages_old"),
    path("notifications/", ov.notifications, name="notifications"),
    path("notifications/read/", ov.notifications_read, name="notifications_read"),
    path("import-report/", views.import_report, name="import_report"),
]
