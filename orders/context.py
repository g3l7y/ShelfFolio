"""Counts for the owner menu (new orders, unread Inbox messages, unread Notifications)."""

from dashboard.permissions import PROMPT_KEY
from django.db.models import Max

from catalog.models import Business

from .models import ContactMessage, Order, OrderSettings, OwnerNotification


def mark_list_viewed(business, model, field):
    """Clear the menu count through the latest item without changing individual read flags."""
    latest = model.objects.filter(business=business).aggregate(last=Max("pk"))["last"] or 0
    Business.objects.filter(pk=business.pk, **{field + "__lt": latest}).update(**{field: latest})
    setattr(business, field, max(getattr(business, field), latest))


def owner_counts(request):
    business = getattr(request, "business", None)
    # Only pages of the owner area (which require an owner login) get these counts.
    if not (business and getattr(request, "in_owner_area", False)):
        return {}
    cfg = OrderSettings.objects.filter(business=business).first()
    orders = Order.objects.filter(business=business, owner_seen=False)
    inbox = ContactMessage.objects.filter(business=business, is_read=False)
    notifications = OwnerNotification.objects.filter(business=business, is_read=False)
    return {
        "owner_pickup_missing": bool(cfg and cfg.pickup_missing),
        "owner_missing_contact": not business.contact_number,
        "owner_missing_email": not business.email,
        "owner_show_connect_prompt": bool(request.session.pop(PROMPT_KEY, False)),
        "owner_new_orders": orders.count(),
        "owner_unread_messages": inbox.count(),
        "owner_notifications_unread": notifications.count(),
        "owner_orders_badge": orders.filter(pk__gt=business.orders_viewed_through).count(),
        "owner_inbox_badge": inbox.filter(pk__gt=business.inbox_viewed_through).count(),
        "owner_notifications_badge": notifications.filter(pk__gt=business.notifications_viewed_through).count(),
    }
