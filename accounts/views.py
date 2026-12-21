from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache

from catalog.models import Business
from dashboard.permissions import PROMPT_KEY, needs_setup

from .emails import send_welcome_email
from .forms import SignupForm, SocialSetupForm


def landing(request):
    stores = Business.objects.filter(is_published=True).order_by("name")[:24]
    return render(request, "platform/landing.html", {"stores": stores})


def privacy(request):
    """Meta asks for a public privacy page before it approves Messenger."""
    shop = Business.objects.filter(slug=settings.DEFAULT_BUSINESS_SLUG).first()
    return render(request, "platform/privacy.html", {"contact": shop.email if shop else ""})


@never_cache
def signup(request):
    if request.user.is_authenticated:
        return redirect("accounts:continue")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        business = form.save()
        login(request, business.owner, backend="django.contrib.auth.backends.ModelBackend")
        send_welcome_email(request, business)
        request.session[PROMPT_KEY] = True  # shows the optional "connect social media" pop-up
        messages.success(request, f"Welcome to ShelfFolio, {business.name}!")
        return redirect("owner:dashboard")
    return render(request, "platform/signup.html", {"form": form})


@login_required(login_url="owner:login")
@never_cache
def continue_after_google(request):
    """Where Google sign-in lands: new Google accounts finish setup, returning owners go in."""
    return redirect("accounts:setup" if needs_setup(request.user) else "owner:dashboard")


@login_required(login_url="owner:login")
@never_cache
def setup(request):
    """First Google sign-in: ask for business name, password and contact number."""
    if not needs_setup(request.user):
        return redirect("owner:dashboard")
    business = Business.objects.filter(owner=request.user).first()
    form = SocialSetupForm(request.POST or None, user=request.user, business=business)
    if request.method == "POST" and form.is_valid():
        business = form.save()
        update_session_auth_hash(request, request.user)  # the password changed; stay logged in
        send_welcome_email(request, business)
        request.session[PROMPT_KEY] = True
        messages.success(request, f"Welcome to ShelfFolio, {business.name}!")
        return redirect("owner:dashboard")
    return render(request, "platform/setup.html", {"form": form, "email": request.user.email})
