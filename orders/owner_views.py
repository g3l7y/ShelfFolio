"""The Orders section of the owner area. Every query is limited to the owner's own business."""

from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from dashboard.permissions import owner_required

from . import channels, notify, printdocs, services
from .forms import OwnerItemForm
from .models import ContactMessage, Order, OrderItem, OrderNote, OrderSettings, OwnerNotification


def _order(request, pk):
    return get_object_or_404(
        Order.objects.prefetch_related("items__product", "items__variant", "notes", "history", "outbound"), pk=pk, business=request.business
    )


@owner_required
def order_list(request):
    status = request.GET.get("status", "open")
    q = (request.GET.get("q") or "").strip()
    qs = Order.objects.filter(business=request.business).prefetch_related("items__product", "items__variant")
    if status == "open":
        qs = qs.exclude(status__in=[Order.Status.DELIVERED, Order.Status.CANCELLED])
    elif status in Order.Status.values:
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(Q(reference__icontains=q) | Q(name__icontains=q) | Q(phone__icontains=q))
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    counts = dict(Order.objects.filter(business=request.business).values_list("status").annotate(n=Count("pk")).order_by())
    counts["open"] = sum(n for s, n in counts.items() if s not in Order.FINAL)
    tabs = [(v, label, counts.get(v, 0)) for v, label in [("open", "Open")] + list(Order.Status.choices)]
    for order in page.object_list:  # the one button that moves this order forward, if it is free to move
        order.next_step = next(((v, label) for v, label, ok, _w in order.next_statuses() if ok and v != Order.Status.CANCELLED), None)
    return render(request, "owner/orders.html", {"page": page, "status": status, "q": q, "tabs": tabs})


@owner_required
def order_detail(request, pk):
    order = _order(request, pk)
    if not order.owner_seen:
        Order.objects.filter(pk=order.pk).update(owner_seen=True)
    OwnerNotification.objects.filter(business=request.business, link=notify._owner_path(order), is_read=False).update(is_read=True)
    return render(request, "owner/order_detail.html", {
        "order": order, "item_form": OwnerItemForm(), "links": services.contact_links(order),
        "options": order.next_statuses(),
        "next_step": next(((v, label) for v, label, ok, _w in order.next_statuses() if ok and v != Order.Status.CANCELLED), None),
    })


@owner_required
@require_POST
def order_status(request, pk):
    order = _order(request, pk)
    target = request.POST.get("status", "")
    allowed = {v: ok for v, _l, ok, _w in order.next_statuses()}
    if target not in allowed:
        messages.error(request, "That status can't be chosen right now.")
    elif not allowed[target]:
        why = next(w for v, _l, _ok, w in order.next_statuses() if v == target)
        messages.error(request, why or "That status can't be chosen yet.")
    else:
        order.set_status(target, by="owner", reason=(request.POST.get("reason") or "")[:300])
        notify.status_changed(order, request)
        messages.success(request, f"Order is now {order.get_status_display()}.")
    return redirect("owner:order_detail", pk=order.pk)


@owner_required
@require_POST
def order_checklist(request, pk):
    """Save which items are ticked as prepared."""
    order = _order(request, pk)
    if order.status != Order.Status.PREPARING:
        messages.error(request, "The checklist is only used while the order is Preparing.")
        return redirect("owner:order_detail", pk=order.pk)
    ticked = {int(x) for x in request.POST.getlist("prepared") if x.isdigit()}
    changed = False
    for item in order.items.filter(is_removed=False):
        want = item.pk in ticked
        if item.is_prepared != want:
            item.is_prepared = want
            item.save(update_fields=["is_prepared"])
            changed = True
    if changed and order.confirm_state != Order.Confirm.NONE:
        order.reset_confirmation()  # the list changed after the shopper was asked
    messages.success(request, "Checklist saved.")
    return redirect("owner:order_detail", pk=order.pk)


@owner_required
def order_print(request, pk):
    """One order as a clean checklist to print or save as a picture."""
    order = _order(request, pk)
    doc = printdocs.order_doc(order, request.business, for_owner=True)
    ctx = printdocs.page_context(doc, reverse("owner:order_detail", args=[order.pk]), "Back to the order")
    return render(request, "print/doc.html", ctx)


@owner_required
def orders_picking(request):
    """One picking list for the orders the owner ticked on the Orders page."""
    ids = []
    for raw in request.GET.getlist("ids"):
        ids += [int(x) for x in raw.split(",") if x.strip().isdigit()]
    ids = list(dict.fromkeys(ids))[: printdocs.MAX_PICKING_ORDERS]
    orders = list(
        Order.objects.filter(business=request.business, pk__in=ids)
        .prefetch_related("items").order_by("created_at", "pk")
    )
    if not orders:
        messages.error(request, "Tick at least one order first, then press “Picking list”.")
        return redirect("owner:orders")
    doc = printdocs.picking_doc(orders, request.business)
    ctx = printdocs.page_context(doc, reverse("owner:orders"), "Back to orders")
    return render(request, "print/doc.html", ctx)


@owner_required
@require_POST
def order_add_item(request, pk):
    order = _order(request, pk)
    if order.status not in Order.EDITABLE:
        messages.error(request, "Items can only be added while the order is In Progress or Preparing.")
        return redirect("owner:order_detail", pk=order.pk)
    form = OwnerItemForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Please enter an item name and a quantity.")
        return redirect("owner:order_detail", pk=order.pk)
    d = form.cleaned_data
    OrderItem.objects.create(
        order=order, name=d["name"], detail=d["detail"], qty=d["qty"], unit_price=d["unit_price"],
        added_by=OrderItem.AddedBy.OWNER,
    )
    order.reset_confirmation()  # the shopper must confirm the new list
    order.save(update_fields=["updated_at"])
    OrderNote.objects.create(order=order, who=OrderNote.Who.SYSTEM, body=f"The store added {d['qty']} x {d['name']} to the order.")
    messages.success(request, "Item added. The shopper will be asked to confirm it.")
    return redirect("owner:order_detail", pk=order.pk)


@owner_required
@require_POST
def order_remove_item(request, pk, item_pk):
    order = _order(request, pk)
    item = get_object_or_404(order.items, pk=item_pk, is_removed=False)
    if order.status not in Order.EDITABLE:
        messages.error(request, "Items can only be removed while the order is In Progress or Preparing.")
        return redirect("owner:order_detail", pk=order.pk)
    item.is_removed = True
    item.save(update_fields=["is_removed"])
    order.reset_confirmation()
    OrderNote.objects.create(order=order, who=OrderNote.Who.SYSTEM, body=f"The store removed {item.qty} x {item.name} from the order.")
    messages.success(request, "Item removed.")
    return redirect("owner:order_detail", pk=order.pk)


@owner_required
@require_POST
def order_request_confirmation(request, pk):
    order = _order(request, pk)
    if not order.can_request_confirmation:
        messages.error(request, "Tick every item on the checklist first (the order must be Preparing).")
        return redirect("owner:order_detail", pk=order.pk)
    order.confirm_state = Order.Confirm.REQUESTED
    order.save(update_fields=["confirm_state", "updated_at"])
    notify.confirmation_requested(order, request)
    messages.success(request, "The shopper was asked to confirm the order.")
    return redirect("owner:order_detail", pk=order.pk)


@owner_required
@require_POST
def order_message(request, pk):
    order = _order(request, pk)
    text = (request.POST.get("message") or "").strip()[:2000]
    if text:
        OrderNote.objects.create(order=order, who=OrderNote.Who.OWNER, body=text)
        notify.owner_message(order, text, request)
        messages.success(request, "Message sent to the shopper's order page.")
    return redirect("owner:order_detail", pk=order.pk)


@owner_required
def message_list(request):
    qs = ContactMessage.objects.filter(business=request.business)
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "owner/messages.html", {"page": page})


@owner_required
@require_POST
def message_read(request, pk):
    msg = get_object_or_404(ContactMessage, pk=pk, business=request.business)
    msg.is_read = request.POST.get("unread") is None
    msg.save(update_fields=["is_read"])
    return redirect("owner:messages")


@owner_required
def notifications(request):
    """Real events only: new orders, new messages, and what shoppers do with their orders."""
    qs = OwnerNotification.objects.filter(business=request.business)
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(request, "owner/notifications.html", {"page": page})


@owner_required
@require_POST
def notifications_read(request):
    OwnerNotification.objects.filter(business=request.business, is_read=False).update(is_read=True)
    return redirect("owner:notifications")


@owner_required
@require_POST
def test_email(request):
    """Sends one real email to the owner so they can see whether Gmail is connected. Honest about the result."""
    from django.core.mail import send_mail

    state, text = channels.email_status()
    to = request.business.email or OrderSettings.for_business(request.business).notify_email_to
    if state != "connected":
        messages.error(request, text)
    elif not to:
        messages.error(request, "Add an email address (Account Details, or Preferences) to send the test to.")
    else:
        try:
            send_mail("ShelfFolio test email", "If you can read this, ShelfFolio can send email. Orders and welcome emails will work.", settings.DEFAULT_FROM_EMAIL, [to], fail_silently=False)
        except Exception as exc:  # noqa: BLE001 - show the real reason
            messages.error(request, f"The test email could not be sent: {str(exc)[:200]}. Check the app password in .env.")
        else:
            messages.success(request, f"Test email sent to {to}. Check the inbox (and Spam).")
    return redirect("owner:account_preferences")
