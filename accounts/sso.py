"""Google sign-in glue (django-allauth).

ShelfFolio (owners) and each storefront (shoppers) are separate systems, and Google sign-in keeps
them separate:

* from the ShelfFolio sign-up / owner login page: only OWNER accounts (Django users in the Owner
  group, with a starter Business if new) are created or used. A Google email that already belongs
  to a non-owner user is refused;
* from a storefront login / sign-up page: only a shopper account (Customer) of THAT store is
  created or used. No Django user and no allauth social account is created for a shopper at all,
  so a shopper can never log in to ShelfFolio, and a shopper of one store is not one at another.

The kind is remembered in the session by the start views below, before the visitor leaves for Google.
"""

from urllib.parse import quote

from allauth.account.adapter import DefaultAccountAdapter
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.models import Group
from django.db import transaction
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache

from catalog import shoppers
from catalog.models import Business, Customer
from dashboard.permissions import OWNER_GROUP, is_owner

SESSION_KEY = "sso_intent"


def is_configured():
    return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)


def _safe_next(request, fallback):
    target = request.GET.get("next") or ""
    ok = url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    return target if ok and target.startswith("/") else fallback


def _store_home(business):
    return reverse("storefront:home", args=[business.slug])


def _go_to_google(request, intent, next_url):
    request.session[SESSION_KEY] = intent
    return redirect(f"{reverse('google_login')}?next={next_url}")


@never_cache
def google_owner(request):
    """Start Google sign-in from the owner sign-up or login page."""
    if not is_configured():
        messages.error(request, "Google sign-in is not set up yet.")
        return redirect("owner:login")
    return _go_to_google(request, {"role": "owner"}, reverse("accounts:continue"))


def start_customer(request, business):
    """Start Google sign-in from a storefront page (called by catalog.customer_views)."""
    from catalog.customer_views import _home, _url

    if not is_configured():
        messages.error(request, "Google sign-in is not set up for this shop yet.")
        return redirect(_url(request, "customer_login"))
    next_url = _safe_next(request, _home(request))
    intent = {
        "role": "customer",
        "business": business.pk,
        "fail": _url(request, "customer_login"),
        "next": next_url,
    }
    return _go_to_google(request, intent, next_url)


class AccountAdapter(DefaultAccountAdapter):
    def is_open_for_signup(self, request):
        return False  # accounts are only made by our own sign-up forms or by Google sign-in


class SocialAdapter(DefaultSocialAccountAdapter):
    def is_open_for_signup(self, request, sociallogin):
        return True

    def _fail(self, request, message, intent):
        messages.error(request, message)
        if intent.get("role") == "owner":
            raise ImmediateHttpResponse(redirect("owner:login"))
        raise ImmediateHttpResponse(redirect(intent.get("fail") or "accounts:landing"))

    def pre_social_login(self, request, sociallogin):
        intent = request.session.get(SESSION_KEY) or {}
        email = (sociallogin.user.email or "").strip().lower()
        verified = any(e.verified for e in sociallogin.email_addresses)
        if not sociallogin.is_existing and (not email or not verified):
            self._fail(request, "Your Google email is not verified, so we cannot use it.", intent)
        role = intent.get("role")
        if role == "customer":
            self._shopper_login(request, sociallogin, intent, email, verified)
        elif role != "owner":
            self._fail(request, "Please start from a Log in or Sign up page.", intent)

        # From here on: ShelfFolio owner sign-in. Only owners may use it.
        user = sociallogin.user if sociallogin.is_existing else self._user_by_email(email)
        if user is None:
            return
        if not user.is_active:
            self._fail(request, "This account is switched off.", intent)
        if not is_owner(user):
            self._fail(
                request,
                "This email cannot be used for ShelfFolio. Create a ShelfFolio account to use it.",
                intent,
            )
        if not sociallogin.is_existing:
            sociallogin.connect(request, user)  # same email, same owner: link Google to it

    def _shopper_login(self, request, sociallogin, intent, email, verified):
        """Log in (or create) the shopper of the store this started from, then stop allauth."""
        business = Business.objects.filter(pk=intent.get("business")).first()
        if business is None or not email or not verified:
            self._fail(request, "Your Google email is not verified, so we cannot use it.", intent)
        customer = Customer.objects.filter(business=business, email__iexact=email).first()
        is_new = customer is None
        if is_new:
            # A Google account never used at this store before acts as a sign-up: the account is
            # made now, with only the name Google gives, and the shopper must finish the set-up
            # pop-up (username, password, address, number) before they can use the store.
            user = sociallogin.user
            name = " ".join(
                (f"{user.first_name} {user.last_name}".strip() or email.split("@")[0]).split()
            )[:120]
            customer = Customer(business=business, email=email, full_name=name)
            customer.set_unusable_password()
            customer.save()
        elif not customer.is_active:
            self._fail(request, "This account is switched off.", intent)
        request.session.pop(SESSION_KEY, None)
        shoppers.login(request, customer)
        if not customer.profile_complete:
            target = reverse("storefront:customer_complete", args=[business.slug])
            next_url = intent.get("next") or ""
            if next_url and next_url != _store_home(business):
                target += f"?next={quote(next_url)}"
            raise ImmediateHttpResponse(redirect(target))
        messages.success(request, f"Welcome back, {customer.full_name}!")
        raise ImmediateHttpResponse(redirect(intent.get("next") or _store_home(business)))

    @staticmethod
    def _user_by_email(email):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        return (
            User.objects.filter(email__iexact=email).first()
            or User.objects.filter(username__iexact=email).first()
        )

    @transaction.atomic
    def save_user(self, request, sociallogin, form=None):
        intent = request.session.get(SESSION_KEY) or {}
        if intent.get("role") != "owner":
            raise ImmediateHttpResponse(redirect("accounts:landing"))
        user = sociallogin.user
        email = user.email.strip().lower()
        user.username, user.email = email, email
        user.set_unusable_password()
        user.save()
        sociallogin.save(request)
        # Only owners are ever saved as Django users (shoppers never reach this point).
        # The business itself is created when they finish the set-up pop-up (accounts.views.setup);
        # until then the account has no password and cannot open the owner area.
        user.groups.add(Group.objects.get_or_create(name=OWNER_GROUP)[0])
        return user
