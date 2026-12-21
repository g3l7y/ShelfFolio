import re
from decimal import Decimal

from django import forms

from catalog.address_forms import AddressFields

from .models import Order, OrderSettings
from .notify import SHOPPER_CHANNELS
from .services import assess, blocked_message, clean_handle


def _style(form):
    for field in form.fields.values():
        if isinstance(field.widget, forms.CheckboxInput):
            field.widget.attrs["class"] = "form-check-input"
        elif isinstance(field.widget, forms.RadioSelect):
            field.widget.attrs["class"] = "form-check-input"
        elif isinstance(field.widget, forms.CheckboxSelectMultiple):
            field.widget.attrs["class"] = "form-check-input"
        elif isinstance(field.widget, forms.Select):
            field.widget.attrs["class"] = "form-select"
        else:
            field.widget.attrs["class"] = "form-control"


def clean_phone(value):
    value = (value or "").strip()
    digits = re.sub(r"\D", "", value)
    if not re.fullmatch(r"[\d+\-\s().]+", value) or not 7 <= len(digits) <= 15:
        raise forms.ValidationError("Enter a phone number we can reach, for example 0917 123 4567.")
    return value


class Honeypot(forms.Form):
    """A field real people never see. If it is filled in, a bot did it."""

    website = forms.CharField(required=False, widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"}))

    def clean_website(self):
        if self.cleaned_data.get("website"):
            raise forms.ValidationError("Could not send this form.")
        return ""


class CheckoutForm(AddressFields, Honeypot):
    name = forms.CharField(label="Your name", max_length=120)
    phone = forms.CharField(label="Mobile number", max_length=40)
    email = forms.EmailField(label="Email (optional)", required=False, max_length=120)
    messenger = forms.CharField(label="Facebook / Messenger profile link", required=False, max_length=300,
                                widget=forms.TextInput(attrs={"placeholder": "https://www.facebook.com/your.name", "inputmode": "url"}))
    fulfilment = forms.ChoiceField(choices=Order.Fulfilment.choices, widget=forms.RadioSelect, initial="pickup")
    street = forms.CharField(label="House no. and street", required=False, max_length=200)
    payment = forms.ChoiceField(
        label="How will you pay?", required=False, widget=forms.RadioSelect,
        choices=[("in_person", "Pay in person"), ("cod", "Cash on delivery"), ("online", "Pay online first")],
    )
    notes = forms.CharField(
        label="Notes for the store (optional)", required=False, max_length=2000,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Questions, an item that is out of stock or not in our list, or anything we should know."}),
    )
    notify_via = forms.MultipleChoiceField(
        label="Tell me about my order by", required=False, choices=SHOPPER_CHANNELS,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, settings_obj=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.s = settings_obj
        self.blocked = False
        choices = []
        if settings_obj is None or settings_obj.allow_pickup:
            choices.append(("pickup", "Pickup"))
        if settings_obj is None or settings_obj.allow_delivery:
            choices.append(("delivery", "Delivery"))
        self.fields["fulfilment"].choices = choices
        _style(self)
        self.fields["messenger"].label_hint = "Optional. So the store can contact you about your orders."
        self.fields["website"].label = "Leave this empty"
        from . import channels

        if not channels.meta_configured():  # automatic Messenger is optional and off
            self.fields["notify_via"].choices = [c for c in self.fields["notify_via"].choices if c[0] in ("email", "sms")]

    def clean_phone(self):
        return clean_phone(self.cleaned_data["phone"])

    def clean_messenger(self):
        from accounts.handles import clean_profile_link

        return clean_profile_link(self.cleaned_data["messenger"])

    def clean(self):
        data = super().clean()
        if data.get("fulfilment") == "delivery":
            if not data.get("street"):
                self.add_error("street", "Please enter your house number and street for delivery.")
            self.clean_address(data)  # province, city and barangay must be picked and agree
        if data.get("fulfilment") and self.s is not None and not self.errors.get("city"):
            rules = assess(self.s, data["fulfilment"], data.get("city", ""), data.get("province", ""))
            if rules["blocked"]:
                self.blocked = True
                self.add_error("city", blocked_message(self.s.business, self.s))
            else:
                allowed = [v for v, _l in rules["pay_options"]]
                if data.get("payment") and data["payment"] not in allowed:
                    self.add_error("payment", "That payment choice isn't available for this order. Please pick one of the options shown.")
                data["payment"] = data.get("payment") or allowed[0]
        via = list(data.get("notify_via") or [])
        if "email" in via and not data.get("email"):
            self.add_error("email", "Enter your email, or untick Email.")
        if "messenger" in via and not data.get("messenger"):
            self.add_error("messenger", "Paste your Facebook profile link, or untick Messenger.")
        data["notify_via"] = via
        return data


class ContactForm(Honeypot):
    name = forms.CharField(label="Your name", max_length=120)
    phone = forms.CharField(label="Mobile number", required=False, max_length=40)
    email = forms.EmailField(label="Email", required=False, max_length=120)
    message = forms.CharField(label="Your message", max_length=2000, widget=forms.Textarea(attrs={"rows": 5}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)

    def clean_phone(self):
        value = self.cleaned_data["phone"]
        return clean_phone(value) if value.strip() else ""

    def clean(self):
        data = super().clean()
        if not data.get("phone") and not data.get("email"):
            self.add_error("phone", "Give a mobile number or an email so the owner can reply.")
        return data


class TrackForm(Honeypot):
    reference = forms.CharField(label="Order number", required=False, max_length=12)
    phone = forms.CharField(label="Mobile number used on the order", required=False, max_length=40)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)

    def clean(self):
        data = super().clean()
        data["reference"] = (data.get("reference") or "").strip().upper()
        data["phone"] = (data.get("phone") or "").strip()
        if not data["reference"] and not data["phone"]:
            raise forms.ValidationError("Enter your order number or your mobile number.")
        return data


class ShopperAddForm(forms.Form):
    """The shopper adds a note and/or one more item to an order that is not confirmed yet."""

    item_name = forms.CharField(label="Item to add", required=False, max_length=200)
    qty = forms.IntegerField(label="Quantity", required=False, min_value=1, max_value=999, initial=1)
    note = forms.CharField(label="Note", required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)

    def clean(self):
        data = super().clean()
        if not data.get("item_name") and not data.get("note"):
            raise forms.ValidationError("Type an item or a note first.")
        if data.get("item_name") and not data.get("qty"):
            data["qty"] = 1
        return data


class DeclineForm(forms.Form):
    reason = forms.CharField(
        label="Why are you declining?", max_length=2000,
        widget=forms.Textarea(attrs={"rows": 3}),
        error_messages={"required": "Please tell the owner why you are declining."},
    )

    def clean_reason(self):
        reason = self.cleaned_data["reason"].strip()
        if not reason:
            raise forms.ValidationError("Please tell the owner why you are declining.")
        return reason


class OwnerItemForm(forms.Form):
    name = forms.CharField(label="Item name", max_length=250)
    detail = forms.CharField(label="Size or details", required=False, max_length=200)
    qty = forms.IntegerField(label="Qty", min_value=1, max_value=999, initial=1)
    unit_price = forms.DecimalField(label="Price each (optional)", required=False, min_value=Decimal("0.01"), max_digits=10, decimal_places=2)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)


class OrderSettingsForm(forms.ModelForm):
    class Meta:
        model = OrderSettings
        exclude = ["business"]
        labels = {
            "allow_pickup": "Allow pickup",
            "allow_delivery": "Allow delivery",
            "local_areas": "Free-delivery towns (one per line)",
            "local_fee": "Delivery fee inside those towns",
            "local_estimate": "Estimate inside those towns",
            "outside_fee": "Delivery fee outside (leave empty if you will tell each shopper)",
            "outside_estimate": "Estimate outside",
            "pickup_estimate": "Pickup estimate",
            "pickup_address": "Pickup address (required while pickup is on: where shoppers collect their orders)",
            "pickup_hours": "Pickup hours (required while pickup is on, for example Mon to Sat, 9 AM to 6 PM)",
            "pickup_notes": "Pickup instructions (optional, for example: ask for Ana at the front desk)",
            "allow_outside": "Allow orders from outside my area",
            "outside_delivered_by": "Delivery outside your home area",
            "delivery_platform": "Delivery platform name",
            "accept_online": "Accept online payment (GCash, bank transfer or card)",
            "accept_cod": "Accept cash on delivery",
            "outside_pay_note": "Note to shoppers about payment (optional)",
            "notify_email": "Email me about orders",
            "notify_email_to": "Email address",
            "notify_sms": "Text me about orders",
            "notify_sms_to": "Mobile number",
            "notify_messenger": "Message me on Messenger",
            "messenger_handle": "Facebook / Messenger name",
        }
        widgets = {
            "local_areas": forms.Textarea(attrs={"rows": 2}),
            "limit_areas": forms.Textarea(attrs={"rows": 2}),
            "outside_pay_note": forms.Textarea(attrs={"rows": 3, "placeholder": "Example: Lalamove collects the cash and I receive it from them after the delivery."}),
            "outside_delivered_by": forms.RadioSelect,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from . import channels

        if not channels.meta_configured():  # hidden unless a Meta page token is configured
            for name in ("notify_messenger", "messenger_handle"):
                del self.fields[name]
        for name in ("outside_delivered_by", "delivery_platform"):
            self.fields[name].required = False  # a missing value keeps the safe default below
        _style(self)

    def _default(self, name):
        return self._meta.model._meta.get_field(name).get_default()

    def clean(self):
        data = super().clean()
        for name in ("outside_delivered_by",):
            if not data.get(name):
                data[name] = self._default(name)
        if data.get("allow_outside") and data.get("outside_delivered_by") == OrderSettings.DeliveredBy.PLATFORM and not (data.get("delivery_platform") or "").strip():
            self.add_error("delivery_platform", "Type the name of the delivery platform, for example Lalamove.")
        if data.get("allow_outside") and not data.get("accept_online") and not data.get("accept_cod"):
            self.add_error("accept_cod", "Tick at least one way for shoppers outside your area to pay.")
        if data.get("allow_outside") and data.get("accept_cod") \
                and data.get("outside_delivered_by") == OrderSettings.DeliveredBy.PLATFORM \
                and not (data.get("outside_pay_note") or "").strip():
            self.add_error("outside_pay_note", "Explain how the delivery platform gives you the cash, so shoppers know what to expect.")
        if data.get("allow_pickup"):
            if not (data.get("pickup_address") or "").strip():
                self.add_error("pickup_address", "Enter the address where shoppers collect their orders, or turn pickup off.")
            if not (data.get("pickup_hours") or "").strip():
                self.add_error("pickup_hours", "Enter your pickup hours so shoppers know when to come.")
        if not data.get("allow_pickup") and not data.get("allow_delivery"):
            raise forms.ValidationError("Turn on pickup, delivery, or both.")
        for flag, field, label in [x for x in (
            ("notify_email", "notify_email_to", "an email address"),
            ("notify_sms", "notify_sms_to", "a mobile number"),
            ("notify_messenger", "messenger_handle", "your Messenger name"),
        ) if x[0] in self.fields]:
            if data.get(flag) and not data.get(field):
                self.add_error(field, f"Enter {label}, or turn this off.")
        if "messenger_handle" in self.fields and data.get("messenger_handle"):
            data["messenger_handle"] = clean_handle(data["messenger_handle"])
        return data
