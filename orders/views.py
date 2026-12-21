"""Storefront pages for orders. No account is needed for any of them.

A shopper reaches an order only through its private link (/order/<token>/), which is long and
random. Every lookup is limited to the current business, so one store can never open another's
orders, and the tracking-by-number form needs the phone number as well.
"""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.handles import facebook_url
from catalog import cart
from catalog.models import Product, Variant
from catalog.templatetags.shop_tags import sf_reverse
from catalog.views import storefront

from . import channels, notify, printdocs, ratelimit, services
from .meta_webhook import order_link_ref
from .forms import CheckoutForm, ContactForm, DeclineForm, ShopperAddForm, TrackForm
from .models import ContactMessage, Order, OrderItem, OrderNote, OrderSettings
from .notify import SHOPPER_CHANNELS

SESSION_KEY = "my_orders"
TOO_MANY = "You are doing that too often. Please wait a few minutes and try again."


def _remember(request, order):
    mine = request.session.setdefault(SESSION_KEY, {}).setdefault(order.business.slug, [])
    if order.token not in mine:
        mine.insert(0, order.token)
        del mine[20:]
    request.session.modified = True


def _protect(response, referrer="no-referrer"):
    """Order pages hold a secret link and personal details: never cache, never index, never leak."""
    response["Cache-Control"] = "no-store, private"
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Referrer-Policy"] = referrer  # a page with a form needs "same-origin": with "no-referrer" Chrome posts Origin: null and CSRF rejects it
    return response


def _get_order(business, token):
    return get_object_or_404(Order.objects.prefetch_related("items__product", "items__variant", "notes", "history"), business=business, token=token)


# ---------------------------------------------------------------- checkout


def _preferred_updates(customer):
    """How a logged-in shopper asked to be told about orders (only the ways that can work)."""
    via = ["email"] if customer.pref_order_email else []
    if customer.pref_order_messenger and channels.meta_configured():
        via.append("messenger")
    return via


@storefront
@never_cache
def checkout(request, business):
    lines = cart.items(request.session, business)
    if not lines:
        if cart.items(request.session, business, include_unavailable=True):
            messages.warning(request, "The items in your cart are out of stock right now, so there is nothing to check out.")
        else:
            messages.info(request, "Your cart is empty.")
        return redirect(sf_reverse(request, "cart"))
    s = OrderSettings.for_business(business)
    customer = request.customer
    initial = {"fulfilment": "pickup" if s.allow_pickup else "delivery", "notify_via": ["email"] if customer and customer.pref_order_email else []}
    if customer:
        # The same details an account holds: name, number, email, Facebook and saved address.
        initial.update(name=customer.full_name, phone=customer.phone, email=customer.email,
                       messenger=facebook_url(customer.messenger) if customer.messenger else "", street=customer.street,
                       barangay=customer.barangay, city=customer.city, province=customer.province)
    saved_via = _preferred_updates(customer) if customer else []
    if request.method == "POST":
        data = request.POST
        if customer:
            data = request.POST.copy()
            data.setlist("notify_via", saved_via if data.get("email") else [v for v in saved_via if v != "email"])
        form = CheckoutForm(data, settings_obj=s)
        if ratelimit.too_many(request, "order", 8, 3600):
            form.add_error(None, TOO_MANY)
        elif form.is_valid():
            order = services.place_order(business, lines, form.cleaned_data, customer)
            cart.remove_many(request.session, business, [line["key"] for line in lines])
            _remember(request, order)
            notify.order_placed(order, request)
            messages.success(request, f"Order {order.reference} placed. Keep this page's link to follow your order.")
            return redirect(sf_reverse(request, "order_detail", order.token))
    else:
        form = CheckoutForm(initial=initial, settings_obj=s)
    return render(request, "shop/checkout.html", {
        "lines": lines, "total": cart.totals(lines), "form": form, "order_settings": s,
        "delivery_config": services.delivery_config(s),
        "saved_via": [dict(SHOPPER_CHANNELS)[v] for v in saved_via],
        # A shopper whose account already has everything just sees a summary, with a Change button.
        "details_ready": bool(customer) and not form.errors and all(
            form[n].value() for n in ("name", "phone") + (("street", "city", "province") if s.allow_delivery else ())),
    })


# ---------------------------------------------------------------- contact the owner


@storefront
@never_cache
def contact(request, business):
    product = variant = None
    ref = request.POST if request.method == "POST" else request.GET
    if ref.get("product"):
        product = Product.objects.filter(slug=ref.get("product"), business=business, is_active=True).first()
    if product and ref.get("variant", "").isdigit():
        variant = Variant.objects.filter(pk=int(ref["variant"]), product=product).first()
    about = ""
    if product:
        about = product.name + (f" ({variant.label})" if variant and variant.label != "Standard" else "")
    customer = request.customer
    initial = {}
    if customer:
        initial = {"name": customer.full_name, "phone": customer.phone, "email": customer.email}
    if about and request.method != "POST":
        initial["message"] = f"Hello! How much is {about}?"
    if request.method == "POST":
        form = ContactForm(request.POST)
        if ratelimit.too_many(request, "contact", 5, 3600):
            form.add_error(None, TOO_MANY)
        elif form.is_valid():
            d = form.cleaned_data
            msg = ContactMessage.objects.create(
                business=business, customer=customer, name=d["name"], phone=d["phone"], email=d["email"],
                message=d["message"], product=product, product_name=about,
            )
            notify.contact_received(msg, request)
            messages.success(request, "Message sent. The owner will reply using the contact details you gave.")
            return redirect(sf_reverse(request, "contact") + ("?sent=1"))
    else:
        form = ContactForm(initial=initial)
    return render(request, "shop/contact.html", {"form": form, "about": about, "product": product, "variant": variant})


# ---------------------------------------------------------------- finding and viewing orders


def _with_items(qs):
    return qs.prefetch_related("items__product", "items__variant", "history")


def _my_orders(request, business):
    """Orders of a logged-in shopper (their account) plus any placed on this device."""
    tokens = request.session.get(SESSION_KEY, {}).get(business.slug, [])
    found = {o.pk: o for o in _with_items(Order.objects.filter(business=business, token__in=tokens))}
    if request.customer:
        found.update({o.pk: o for o in _with_items(Order.objects.filter(business=business, customer=request.customer))})
    return sorted(found.values(), key=lambda o: o.created_at, reverse=True)


@storefront
@never_cache
def my_orders(request, business, default_tab="track"):
    """One page for every shopper: 'Track current orders' and 'Order history'.

    Logged in: current orders show by themselves and history lists finished ones.
    Guest: type an order number or the mobile number used on the order (history is locked).
    """
    customer = request.customer
    tab = request.GET.get("tab", default_tab)
    if tab not in ("history", "preparing", "receive") or not customer:
        tab = "track"
    form = matches = hidden_done = None
    current = history = []
    if customer:
        mine = _my_orders(request, business)
        current = [o for o in mine if not o.is_final]
        history = [o for o in mine if o.is_final]
    else:
        form = TrackForm(request.POST if request.method == "POST" else None)  # an empty POST must still be validated
        if request.method == "POST":
            if ratelimit.too_many(request, "track", 10, 3600):
                form.add_error(None, TOO_MANY)
            elif form.is_valid():
                reference, phone = form.cleaned_data["reference"], form.cleaned_data["phone"]
                qs = _with_items(Order.objects.filter(business=business))
                if reference:
                    qs = qs.filter(reference=reference)
                found = [o for o in qs if not phone or _same_phone(o.phone, phone)]
                if not reference:  # a number alone finds many orders: show the current ones
                    hidden_done = len([o for o in found if o.is_final])
                    found = [o for o in found if not o.is_final]
                found.sort(key=lambda o: o.created_at, reverse=True)
                for o in found:
                    _remember(request, o)
                matches = found
                if not found and not hidden_done:
                    form.add_error(None, "We could not find an order with those details.")
    preparing = [o for o in current if o.status in (Order.Status.IN_PROGRESS, Order.Status.PREPARING)]
    receive = [o for o in current if o not in preparing]
    shown = {"track": current, "preparing": preparing, "receive": receive, "history": history}[tab]
    return _protect(render(request, "shop/my_orders.html", {
        "shown": shown, "preparing": preparing, "receive": receive,
        "tab": tab, "form": form, "matches": matches, "hidden_done": hidden_done,
        "current": current, "history": history,
    }), referrer="same-origin")


def order_track(request, *args, **kwargs):
    """The old 'Track an Order' address: the same page, opened on the tracking tab."""
    return my_orders(request, *args, default_tab="track", **kwargs)


@storefront
@require_POST
def order_reorder(request, business, token):
    """Put the items of one of my earlier orders back in the cart (logged-in shoppers only)."""
    order = _get_order(business, token)
    if not request.customer or order.customer_id != request.customer.pk:
        messages.info(request, "Log in to order the same items again.")
        return redirect(sf_reverse(request, "customer_login"))
    added = skipped = 0
    for item in order.items.all():
        if item.is_removed or item.variant is None:
            skipped += 1
            continue
        mode = cart.PACK if item.detail.lower().endswith("pack") else cart.PIECE
        if not cart.can_sell(business, item.variant, mode):
            skipped += 1
            continue
        cart.add(request.session, business, item.variant, mode, item.qty)
        added += 1
    if added:
        note = f" {skipped} item{'s' if skipped != 1 else ''} could not be added (no longer available)." if skipped else ""
        messages.success(request, f"{added} item{'s' if added != 1 else ''} from order {order.reference} added to your cart.{note}")
        return redirect(sf_reverse(request, "cart"))
    messages.error(request, "Sorry, none of those items can be ordered again right now.")
    return redirect(sf_reverse(request, "order_detail", order.token))


def _same_phone(a, b):
    a = "".join(c for c in a if c.isdigit())
    b = "".join(c for c in b if c.isdigit())
    return bool(a and b) and a[-9:] == b[-9:]


def _alert_links(order):
    """Link buttons for Messenger alerts the shopper chose but has not linked yet."""
    chosen = {c for c in order.notify_via.split(",") if c}
    urls = services.link_urls(order)
    linked = set(order.contacts.values_list("channel", flat=True))
    return [(c, urls[c]) for c in ("messenger",) if c in chosen and c in urls and c not in linked]


@storefront
@never_cache
def order_detail(request, business, token):
    order = _get_order(business, token)
    _remember(request, order)
    ctx = {
        "order": order, "add_form": ShopperAddForm(), "decline_form": DeclineForm(),
        "order_settings": OrderSettings.for_business(business),
        "alert_links": _alert_links(order), "messenger_code": order_link_ref(order),
    }
    return _protect(render(request, "shop/order_detail.html", ctx), referrer="same-origin")


@storefront
@never_cache
def order_print(request, business, token):
    """A clean checklist of this order to print or save as a picture."""
    order = _get_order(business, token)
    doc = printdocs.order_doc(order, business, for_owner=False)
    ctx = printdocs.page_context(doc, sf_reverse(request, "order_detail", order.token), "Back to my order")
    return _protect(render(request, "print/doc.html", ctx))


def _back(request, order):
    return redirect(sf_reverse(request, "order_detail", order.token))


@storefront
@require_POST
def order_add(request, business, token):
    order = _get_order(business, token)
    if not order.shopper_can_edit:
        messages.error(request, "This order is already confirmed or packed, so it can't be changed. Place a new order instead.")
        return _back(request, order)
    if ratelimit.too_many(request, "order_edit", 30, 3600):
        messages.error(request, TOO_MANY)
        return _back(request, order)
    form = ShopperAddForm(request.POST)
    if not form.is_valid():
        messages.error(request, "; ".join(e for errs in form.errors.values() for e in errs))
        return _back(request, order)
    d = form.cleaned_data
    parts = []
    if d.get("item_name"):
        OrderItem.objects.create(order=order, name=d["item_name"], qty=d["qty"], added_by=OrderItem.AddedBy.SHOPPER)
        parts.append(f"{d['qty']} x {d['item_name']}")
    if d.get("note"):
        OrderNote.objects.create(order=order, who=OrderNote.Who.SHOPPER, body=d["note"])
        parts.append(f"note \"{d['note'][:120]}\"")
    order.reset_confirmation()  # whatever was asked of the shopper is out of date now
    order.save(update_fields=["updated_at"])
    order.owner_seen = False
    order.save(update_fields=["owner_seen"])
    notify.shopper_added(order, ", ".join(parts), request)
    messages.success(request, "Added to your order. The store has been told.")
    return _back(request, order)


@storefront
@require_POST
def order_confirm(request, business, token):
    order = _get_order(business, token)
    if order.confirm_state != Order.Confirm.REQUESTED or order.status != Order.Status.PREPARING:
        messages.error(request, "There is nothing to confirm on this order right now.")
        return _back(request, order)
    if request.POST.get("decision") == "accept":
        order.confirm_state = Order.Confirm.ACCEPTED
        order.save(update_fields=["confirm_state", "updated_at"])
        OrderNote.objects.create(order=order, who=OrderNote.Who.SYSTEM, body="The shopper confirmed the prepared items.")
        order.owner_seen = False
        order.save(update_fields=["owner_seen"])
        notify.shopper_decided(order, True, request=request)
        messages.success(request, "Thank you! Your order is confirmed. The store will pack it next.")
        return _back(request, order)
    form = DeclineForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Please tell the owner why you are declining.")
        return _back(request, order)
    reason = form.cleaned_data["reason"]
    order.confirm_state = Order.Confirm.DECLINED
    order.owner_seen = False
    order.save(update_fields=["confirm_state", "owner_seen", "updated_at"])
    OrderNote.objects.create(order=order, who=OrderNote.Who.SHOPPER, body=f"Declined the prepared order: {reason}")
    notify.shopper_decided(order, False, reason, request)
    messages.info(request, "We told the owner. They will get back to you.")
    return _back(request, order)


@storefront
@require_POST
def order_cancel(request, business, token):
    order = _get_order(business, token)
    if not order.shopper_can_cancel:
        messages.error(request, "This order is already packed, so it can't be cancelled here. Please contact the store.")
        return _back(request, order)
    reason = (request.POST.get("reason") or "").strip()[:300]
    order.set_status(Order.Status.CANCELLED, by="shopper", reason=reason)
    order.owner_seen = False
    order.save(update_fields=["owner_seen"])
    if reason:
        OrderNote.objects.create(order=order, who=OrderNote.Who.SHOPPER, body=f"Cancelled the order: {reason}")
    notify.shopper_cancelled(order, reason, request)
    messages.info(request, "Your order was cancelled.")
    return _back(request, order)
