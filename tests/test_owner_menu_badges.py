import pytest
from django.urls import reverse

from orders.models import ContactMessage, Order, OwnerNotification
from tests.test_shelffolio import make_business

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "route, badge, model, values, read_field",
    [
        ("orders", "owner_orders_badge", Order, {"name": "Ana", "phone": "09171234567", "fulfilment": "pickup"}, "owner_seen"),
        ("messages", "owner_inbox_badge", ContactMessage, {"name": "Ana", "message": "Hello"}, "is_read"),
        ("notifications", "owner_notifications_badge", OwnerNotification, {"title": "New order"}, "is_read"),
    ],
)
def test_badge_clears_on_list_visit_without_reading_items(client, route, badge, model, values, read_field):
    business = make_business("Badge Store", "badge@example.com")
    client.force_login(business.owner)
    first = model.objects.create(business=business, **values)
    dashboard = reverse("owner:dashboard")
    assert client.get(dashboard).context[badge] == 1
    assert client.get(reverse("owner:" + route)).context[badge] == 0
    first.refresh_from_db()
    assert not getattr(first, read_field)
    assert client.get(dashboard).context[badge] == 0
    model.objects.create(business=business, **values)
    assert client.get(dashboard).context[badge] == 1
