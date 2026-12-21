"""Shopper login for storefronts. Completely separate from owner login (django.contrib.auth).

A shopper account (Customer) belongs to one store. The session remembers who is logged in for each
store separately ({"<business id>": <customer id>}), and a customer is only ever accepted for the
store the account was made at, so logging in to one store never works at another.
"""

from django.utils import timezone

from .models import Customer

SESSION_KEY = "shoppers"


def authenticate(business, identifier, password):
    """The active shopper of this store with this username and password, or None.

    Accounts made before usernames existed have none yet, so their email is accepted as well
    (usernames can never contain "@", so the two cannot be confused).
    """
    identifier = (identifier or "").strip().lower()
    if "@" in identifier:
        customer = Customer.objects.filter(business=business, email=identifier).first()
    else:
        customer = Customer.objects.filter(business=business, username=identifier).first()
    if customer is None:
        Customer().set_password(password or "")  # keep timing similar for unknown emails
        return None
    if customer.is_active and customer.check_password(password or ""):
        return customer
    return None


def login(request, customer):
    """Log this shopper in to their own store only."""
    request.session.cycle_key()
    request.session.pop("shopper_social_prompt", None)  # a leftover pop-up is never shown again
    logged_in = dict(request.session.get(SESSION_KEY, {}))
    logged_in[str(customer.business_id)] = customer.pk
    request.session[SESSION_KEY] = logged_in
    request.customer = customer
    Customer.objects.filter(pk=customer.pk).update(last_login=timezone.now())
    from . import wishlist

    wishlist.complete_pending(request, customer)


def logout(request, business):
    """Log out of this store only (other stores and the owner login are untouched)."""
    logged_in = dict(request.session.get(SESSION_KEY, {}))
    if logged_in.pop(str(business.pk), None) is not None:
        request.session[SESSION_KEY] = logged_in
    request.customer = None


def current(request, business):
    """The shopper logged in at this store, or None."""
    customer_id = request.session.get(SESSION_KEY, {}).get(str(business.pk))
    if not customer_id:
        return None
    return Customer.objects.filter(pk=customer_id, business=business, is_active=True).first()
