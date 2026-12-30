"""Orders, owner settings for orders, the owner inbox and the message log.

Everything here belongs to one Business (store-scoped). A shopper does not need an account:
an Order is reached through its private `token` (a long random value in the tracking link).
"""

import secrets
from decimal import Decimal

from django.db import models
from django.utils import timezone

from catalog.models import Business, Customer, Product, Variant


def new_token():
    return secrets.token_urlsafe(24)


def new_reference():
    """A short, readable order number such as 'A7K2-9QXM' (no look-alike letters)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(4)) + "-" + "".join(
        secrets.choice(alphabet) for _ in range(4)
    )


PAYMENT_LABELS = {
    "in_person": "Pay in Person",
    "cod": "Cash on Delivery",
    "online": "Online payment first (GCash, bank or card; the store sends the details)",
}


class OrderSettings(models.Model):
    """How one business takes orders: delivery area and fee, and where it wants to be told."""

    business = models.OneToOneField(Business, on_delete=models.CASCADE, related_name="order_settings")
    allow_pickup = models.BooleanField(default=True)
    allow_delivery = models.BooleanField(default=True)
    # Cities/towns that count as "inside the delivery area" (one per line). Matching ignores
    # accents, capitals and the word "City", so "Dasmarinas" matches "Dasmariñas City".
    local_areas = models.TextField(default="Dasmariñas City, Cavite")
    local_fee = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0"))
    local_estimate = models.CharField(max_length=80, default="Same day to 1 day")
    # None = the owner has not set a fee yet; the shopper is told the owner will confirm it.
    outside_fee = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    outside_estimate = models.CharField(max_length=80, default="1 to 2 days")
    pickup_estimate = models.CharField(max_length=80, default="Same day to 1 day")
    pickup_address = models.CharField(max_length=250, blank=True)
    pickup_hours = models.CharField(max_length=120, blank=True)
    pickup_notes = models.CharField(max_length=250, blank=True)

    # ---- where the owner delivers, and how shoppers outside the home area pay
    # "Home area" is `local_areas` above (default Dasmariñas City).
    class DeliveredBy(models.TextChoices):
        OWNER = "owner", "I deliver it myself"
        PLATFORM = "platform", "A delivery platform delivers it"

    # Ticked = shoppers whose town is not in `local_areas` may still order. Unticked = checkout blocks them.
    allow_outside = models.BooleanField(default=True)
    outside_delivered_by = models.CharField(max_length=10, choices=DeliveredBy.choices, default=DeliveredBy.OWNER)
    delivery_platform = models.CharField(max_length=60, blank=True, default="Lalamove")
    # Payment for deliveries outside the home area. Both ticked = the shopper chooses.
    accept_online = models.BooleanField(default=False)
    accept_cod = models.BooleanField(default=True)
    # Ticked = shoppers inside the home area (and pickup shoppers) may also choose to pay online first.
    accept_online_local = models.BooleanField(default=False)
    outside_pay_note = models.TextField(max_length=500, blank=True)

    # Where new orders are reported. The ShelfFolio inbox always gets everything.
    notify_email = models.BooleanField(default=False)
    notify_email_to = models.EmailField(blank=True)
    notify_sms = models.BooleanField(default=False)
    notify_sms_to = models.CharField(max_length=40, blank=True)

    def __str__(self):
        return f"Order settings of {self.business}"

    @property
    def pickup_missing(self):
        """Pickup is on but shoppers can't be told where to collect."""
        return self.allow_pickup and not self.pickup_address.strip()

    @property
    def pickup_text(self):
        """Plain lines telling a shopper where and when to collect (empty if the owner never said)."""
        lines = []
        if self.pickup_address.strip():
            lines.append(f"Pickup address: {self.pickup_address.strip()}")
        if self.pickup_hours.strip():
            lines.append(f"Pickup hours: {self.pickup_hours.strip()}")
        if self.pickup_notes.strip():
            lines.append(f"Pickup notes: {self.pickup_notes.strip()}")
        return "\n".join(lines)

    @classmethod
    def for_business(cls, business):
        obj, _ = cls.objects.get_or_create(business=business)
        return obj


class Order(models.Model):
    class Status(models.TextChoices):
        IN_PROGRESS = "in_progress", "In Progress"
        PREPARING = "preparing", "Preparing"
        PACKED = "packed", "Packed"
        ON_DELIVERY = "on_delivery", "On Delivery"
        READY_FOR_PICKUP = "ready_for_pickup", "Ready for Pickup"
        DELIVERED = "delivered", "Delivered"  # also used for "picked up"
        CANCELLED = "cancelled", "Cancelled"

    class Fulfilment(models.TextChoices):
        PICKUP = "pickup", "Pickup"
        DELIVERY = "delivery", "Delivery"

    class Confirm(models.TextChoices):
        NONE = "none", "Not asked yet"
        REQUESTED = "requested", "Waiting for the shopper"
        ACCEPTED = "accepted", "Confirmed by the shopper"
        DECLINED = "declined", "Declined by the shopper"

    FINAL = {Status.DELIVERED, Status.CANCELLED}
    # What the owner can move an order to next (Cancelled is always possible until it is final).
    NEXT = {
        Status.IN_PROGRESS: [Status.PREPARING],
        Status.PREPARING: [Status.PACKED],
        Status.PACKED: [Status.ON_DELIVERY, Status.READY_FOR_PICKUP],
        Status.ON_DELIVERY: [Status.DELIVERED],
        Status.READY_FOR_PICKUP: [Status.DELIVERED],
    }
    # While an order is in one of these, the shopper may still add items/notes (until confirmed).
    EDITABLE = {Status.IN_PROGRESS, Status.PREPARING}

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="orders")
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.SET_NULL, related_name="orders")
    reference = models.CharField(max_length=12, unique=True, default=new_reference)
    token = models.CharField(max_length=64, unique=True, default=new_token)

    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=40)
    email = models.EmailField(blank=True)
    social_urls = models.JSONField(default=list, blank=True)  # the shopper's links when the order was placed
    # Comma separated: which ways the shopper wants to be told. "link" = just the tracking link.
    notify_via = models.CharField(max_length=60, blank=True)

    fulfilment = models.CharField(max_length=10, choices=Fulfilment.choices)
    street = models.CharField(max_length=200, blank=True)
    barangay = models.CharField(max_length=100, blank=True)
    city = models.CharField(max_length=100, blank=True)
    province = models.CharField(max_length=100, blank=True)
    is_local = models.BooleanField(default=True)
    delivery_fee = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    estimate = models.CharField(max_length=80, blank=True)
    # How this order is delivered and paid. Only labels: ShelfFolio does not book a rider or take
    # online payments yet. Old orders leave these empty (they were always pay-in-person).
    delivery_by = models.CharField(max_length=10, blank=True)  # "owner" or "platform"
    delivery_platform = models.CharField(max_length=60, blank=True)
    payment_method = models.CharField(max_length=10, blank=True)  # "in_person", "cod" or "online"
    payment_note = models.TextField(max_length=500, blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.IN_PROGRESS)
    confirm_state = models.CharField(max_length=12, choices=Confirm.choices, default=Confirm.NONE)
    # After delivery the shopper says whether the order arrived complete: "" (not yet), "received" or "problem".
    receipt_state = models.CharField(max_length=10, blank=True, default="")
    # How the shopper pays for items added after an online payment ("", "online", "cod" or "in_person").
    extra_payment = models.CharField(max_length=10, blank=True, default="")
    owner_seen = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"Order {self.reference}"

    # ---- display helpers
    @property
    def is_final(self):
        return self.status in self.FINAL

    @property
    def is_pickup(self):
        return self.fulfilment == self.Fulfilment.PICKUP

    @property
    def address_line(self):
        return ", ".join(p for p in (self.street, self.barangay, self.city, self.province) if p)

    @property
    def active_items(self):
        return [i for i in self.items.all() if not i.is_removed]

    @property
    def items_total(self):
        """Sum of the lines that have a price (None if no line has one)."""
        priced = [i.line_total for i in self.active_items if i.line_total is not None]
        return sum(priced, Decimal("0")) if priced else None

    @property
    def all_priced(self):
        items = self.active_items
        return bool(items) and all(i.line_total is not None for i in items)

    @property
    def grand_total(self):
        """Items plus delivery fee, only when every line and the fee are known."""
        if not self.all_priced:
            return None
        if self.fulfilment == self.Fulfilment.DELIVERY:
            if self.delivery_fee is None:
                return None
            return self.items_total + self.delivery_fee
        return self.items_total

    @property
    def delivery_label(self):
        if self.is_pickup:
            return "Pickup"
        if self.delivery_by == "platform":
            return f"Delivery through {self.delivery_platform or 'a delivery platform'}"
        return "Delivered by the store"

    @property
    def payment_label(self):
        return PAYMENT_LABELS.get(self.payment_method) or (
            "Pay in Person on Pickup" if self.is_pickup else "Pay in Person When It Arrives")

    # ---- rules shared by shopper and owner pages
    @property
    def checklist_done(self):
        items = self.active_items
        return bool(items) and all(i.is_prepared for i in items)

    @property
    def added_items(self):
        return [i for i in self.active_items if i.added_by == OrderItem.AddedBy.OWNER]

    @property
    def shopper_can_edit(self):
        """Add items/notes: only while not packed and not already confirmed by the shopper."""
        return self.status in self.EDITABLE and self.confirm_state != self.Confirm.ACCEPTED

    @property
    def shopper_can_cancel(self):
        return self.status in {self.Status.IN_PROGRESS, self.Status.PREPARING}

    @property
    def can_request_confirmation(self):
        return (
            self.status == self.Status.PREPARING
            and self.checklist_done
            and self.confirm_state in (self.Confirm.NONE, self.Confirm.DECLINED)
        )

    @property
    def has_late_items(self):
        """Items that were not in the original cart: added later by the shopper or the store."""
        return any(i.added_by in (OrderItem.AddedBy.SHOPPER, OrderItem.AddedBy.OWNER) for i in self.active_items)

    @property
    def needs_extra_payment(self):
        """Paid online first, then items were added: the shopper picks how to pay for them once the list is confirmed."""
        return (
            self.status == self.Status.PREPARING
            and self.confirm_state == self.Confirm.ACCEPTED
            and self.payment_method == "online"
            and self.has_late_items
            and not self.extra_payment
        )

    @property
    def extra_payment_label(self):
        return PAYMENT_LABELS.get(self.extra_payment, "")

    @property
    def last_owner_note(self):
        note = self.notes.filter(who=OrderNote.Who.OWNER).order_by("-pk").first()
        return note.body if note else ""

    @property
    def can_pack(self):
        return (
            self.status == self.Status.PREPARING
            and self.confirm_state == self.Confirm.ACCEPTED
            and self.checklist_done
            and not self.needs_extra_payment
        )

    def next_statuses(self):
        """Statuses the owner may choose now, as (value, label, allowed, why_not) tuples."""
        if self.is_final:
            return []
        options = []
        for target in self.NEXT.get(self.status, []):
            if target == self.Status.READY_FOR_PICKUP and not self.is_pickup:
                continue
            if target == self.Status.ON_DELIVERY and self.is_pickup:
                continue
            allowed, why = True, ""
            if target == self.Status.PACKED and not self.can_pack:
                allowed = False
                if not self.checklist_done:
                    why = "Tick every item on the checklist first."
                elif self.confirm_state != self.Confirm.ACCEPTED:
                    why = "The shopper must confirm the prepared items first."
                elif self.needs_extra_payment:
                    why = "The shopper must choose how to pay for the added items first."
            options.append((target.value, target.label, allowed, why))
        options.append((self.Status.CANCELLED.value, "Cancel Order", True, ""))
        return options

    @property
    def progress(self):
        """The steps this order goes through, as (label, state) pairs; state is done, current or todo.

        A cancelled order has no progress to show (the status badge says it all)."""
        if self.status == self.Status.CANCELLED:
            return []
        S = self.Status
        last = S.READY_FOR_PICKUP if self.is_pickup else S.ON_DELIVERY
        steps = [S.IN_PROGRESS, S.PREPARING, S.PACKED, last, S.DELIVERED]
        labels = {S.DELIVERED: "Picked up" if self.is_pickup else "Delivered"}
        at = steps.index(S(self.status)) if S(self.status) in steps else 0
        if self.status == S.DELIVERED:
            at = len(steps)  # everything is finished
        return [(labels.get(st, st.label), "done" if i < at else "current" if i == at else "todo")
                for i, st in enumerate(steps)]

    @property
    def cover_item(self):
        """The line added to the cart last: its picture stands for the whole order in lists."""
        items = self.active_items
        return items[-1] if items else None

    @property
    def steps(self):
        """The progress steps with the time each one was reached, for the order pages."""
        reached = {h.new_status: h.created_at for h in self.history.all()}
        S = self.Status
        last = S.READY_FOR_PICKUP if self.is_pickup else S.ON_DELIVERY
        keys = [S.IN_PROGRESS, S.PREPARING, S.PACKED, last, S.DELIVERED]
        return [{"label": label, "state": state, "key": key.value, "at": reached.get(key.value)}
                for key, (label, state) in zip(keys, self.progress)]

    @property
    def headline(self):
        """One friendly sentence telling the shopper where the order is."""
        if self.status == self.Status.PREPARING and self.confirm_state == self.Confirm.REQUESTED:
            return "Please check your items and confirm"
        return {
            self.Status.IN_PROGRESS: "Order placed. Waiting for the store to prepare it",
            self.Status.PREPARING: "The store is preparing your order",
            self.Status.PACKED: "Your order is packed",
            self.Status.ON_DELIVERY: "Your order is on its way",
            self.Status.READY_FOR_PICKUP: "Your order is ready for pickup",
            self.Status.DELIVERED: "You picked up this order" if self.is_pickup else "Your order was delivered",
            self.Status.CANCELLED: "This order was cancelled",
        }.get(self.status, self.status_label)

    @property
    def status_label(self):
        if self.status == self.Status.DELIVERED and self.is_pickup:
            return "Picked Up"
        return self.get_status_display()

    def set_status(self, new_status, by="owner", reason=""):
        old = self.status
        self.status = new_status
        if new_status == self.Status.PREPARING:
            # A fresh checklist: nothing is ticked yet and nothing has been confirmed.
            self.items.update(is_prepared=False)
            self.confirm_state = self.Confirm.NONE
        self.save(update_fields=["status", "confirm_state", "updated_at"])
        StatusChange.objects.create(order=self, old_status=old, new_status=new_status, by=by, reason=reason)

    def reset_confirmation(self):
        if self.confirm_state != self.Confirm.NONE:
            self.confirm_state = self.Confirm.NONE
            self.save(update_fields=["confirm_state", "updated_at"])


class OrderItem(models.Model):
    class AddedBy(models.TextChoices):
        CART = "cart", "From the cart"
        SHOPPER = "shopper", "Added by the shopper"
        OWNER = "owner", "Added by the owner"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey(Variant, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    product = models.ForeignKey(Product, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    name = models.CharField(max_length=250)  # a snapshot, or free text for items not in the catalog
    detail = models.CharField(max_length=200, blank=True)  # variant label and pack/piece
    shopper_note = models.TextField(max_length=1000, blank=True)
    qty = models.PositiveIntegerField(default=1)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    price_shown = models.BooleanField(default=True)  # the owner hid this price from shoppers
    added_by = models.CharField(max_length=10, choices=AddedBy.choices, default=AddedBy.CART)
    is_prepared = models.BooleanField(default=False)
    is_removed = models.BooleanField(default=False)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return f"{self.qty} x {self.name}"

    @property
    def line_total(self):
        if self.unit_price is None:
            return None
        return self.unit_price * self.qty

    @property
    def shown_total(self):
        return self.line_total if self.price_shown else None

    @property
    def picture(self):
        """The variant's or product's picture for this line, or None."""
        product = self.product
        if self.variant and self.variant.image:
            return self.variant.image
        if product:
            return product.thumbnail or product.image or None
        return None

    @property
    def in_catalog(self):
        return self.variant_id is not None


class OrderNote(models.Model):
    """The conversation on an order: shopper notes, owner messages and automatic lines."""

    class Who(models.TextChoices):
        SHOPPER = "shopper", "Shopper"
        OWNER = "owner", "Owner"
        SYSTEM = "system", "System"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="notes")
    who = models.CharField(max_length=10, choices=Who.choices)
    body = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]


class StatusChange(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="history")
    old_status = models.CharField(max_length=20, blank=True)
    new_status = models.CharField(max_length=20)
    by = models.CharField(max_length=10, default="owner")
    reason = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]

    @property
    def label(self):
        return Order.Status(self.new_status).label


class ContactMessage(models.Model):
    """A message from a shopper (no account needed), for example about a product with no price."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="contact_messages")
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    message = models.TextField(max_length=2000)
    product = models.ForeignKey(Product, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    product_name = models.CharField(max_length=250, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class OwnerNotification(models.Model):
    """The ShelfFolio inbox of one business owner."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="owner_notifications")
    title = models.CharField(max_length=140)
    body = models.CharField(max_length=300, blank=True)
    link = models.CharField(max_length=300, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class OutboundMessage(models.Model):
    """A record of every message ShelfFolio tried to send outside the website, and what happened.

    Nothing is hidden here: a message that could not be delivered automatically is recorded as
    such, so the owner knows to reach the person by hand (the page shows ready-made links).
    """

    class Result(models.TextChoices):
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        NOT_CONNECTED = "not_connected", "Not connected (send by hand)"

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="outbound_messages")
    order = models.ForeignKey(Order, null=True, blank=True, on_delete=models.CASCADE, related_name="outbound")
    audience = models.CharField(max_length=10)  # "owner" or "shopper"
    channel = models.CharField(max_length=20)
    recipient = models.CharField(max_length=200, blank=True)
    subject = models.CharField(max_length=200, blank=True)
    body = models.TextField(blank=True)
    result = models.CharField(max_length=20, choices=Result.choices)
    detail = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at", "-pk"]
