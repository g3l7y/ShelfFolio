"""Storefront links for the original store (Emel James Store) in tests."""

from django.conf import settings
from django.urls import reverse


def sf(name, *args, **kwargs):
    """Like reverse(name, args=[...]) but for the page of the original store's storefront."""
    return reverse(f"storefront:{name}", args=[settings.DEFAULT_BUSINESS_SLUG, *args], **kwargs)


PW = "Sh0pper-pass-91"


def signup_data(email="mia@example.com", **extra):
    """A complete, valid shopper sign-up form."""
    data = {
        "first_name": "Mia", "last_name": "Cruz", "username": email.split("@")[0].replace("+", "") + "_x",
        "email": email, "password": PW, "confirm_password": PW,
        "street": "12 Rizal St", "barangay": "Burol", "city": "Dasmarinas City",
        "province": "Cavite", "phone": "0917 123 4567",
    }
    data.update(extra)
    return data


def make_shopper(business, email="mia@example.com", **fields):
    """A shopper with a complete profile (no sign-up page needed)."""
    from catalog.models import Customer

    values = {"full_name": "Mia Cruz", "username": email.split("@")[0].replace("+", "") + "_x",
              "phone": "0917 123 4567", "street": "12 Rizal St", "barangay": "Burol",
              "city": "Dasmarinas City", "province": "Cavite", "welcome_sent": True}
    values.update(fields)
    customer = Customer(business=business, email=email, **values)
    customer.set_password(PW)
    customer.save()
    return customer
