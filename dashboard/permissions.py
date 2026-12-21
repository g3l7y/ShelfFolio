"""Who may use the owner area: users in the 'Owner' group (or Django superusers).

Each owner manages one Business (request.business). An owner without a Business of their own
(an older account created before ShelfFolio, or a superuser) manages the original store.
"""

from functools import wraps

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.views.decorators.cache import never_cache

from catalog.models import Business

OWNER_GROUP = "Owner"
PROMPT_KEY = "sf_connect_prompt"  # set after sign-up: show the optional social-media pop-up once


def business_for(user):
    return Business.objects.filter(owner=user).first() or Business.default()


def is_owner(user):
    if not (user.is_authenticated and user.is_active):
        return False
    return user.is_superuser or user.groups.filter(name=OWNER_GROUP).exists()


def needs_setup(user):
    """A Google sign-up that has not finished the set-up pop-up (it has no password yet)."""
    return user.is_authenticated and not user.is_superuser and not user.has_usable_password()


def owner_required(view):
    """Anonymous visitors go to the login page; logged-in non-owners get 403."""

    @wraps(view)
    @never_cache
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), settings.LOGIN_URL)
        if not is_owner(request.user):
            raise PermissionDenied
        if needs_setup(request.user):
            return redirect("accounts:setup")
        request.business = business_for(request.user)
        request.in_owner_area = True
        return view(request, *args, **kwargs)

    return wrapper
