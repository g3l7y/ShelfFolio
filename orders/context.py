"""Counts for the owner menu (new orders, unread Inbox messages, unread Notifications)."""

from dashboard.permissions import PROMPT_KEY

from .models import ContactMessage, Order, OrderSettings, OwnerNotification


def owner_counts(request):
    business = getattr(request, "business", None)
    # Only pages of the owner area (which require an owner login) get these counts.
    if not (business and getattr(request, "in_owner_area", False)):
        return {}
    cfg = OrderSettings.objects.filter(business=business).first()
    return {
        "owner_pickup_missing": bool(cfg and cfg.pickup_missing),
        "owner_missing_contact": not business.contact_number,
        "owner_missing_email": not business.email,
        "owner_show_connect_prompt": bool(request.session.pop(PROMPT_KEY, False)),
        "owner_new_orders": Order.objects.filter(business=business, owner_seen=False).count(),
        "owner_unread_messages": ContactMessage.objects.filter(business=business, is_read=False).count(),
        "owner_notifications_unread": OwnerNotification.objects.filter(business=business, is_read=False).count(),
    }
