from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from urllib.parse import quote

from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.handles import facebook_url

import time

from django.core.cache import cache
from django.http import JsonResponse
from django.utils import timezone

from orders import channels, ratelimit

from . import credentials, shopper_emails, shoppers
from .customer_forms import (
    CodeForm,
    CurrentPasswordForm,
    CustomerCompleteForm,
    CustomerLoginForm,
    CustomerProfileForm,
    CustomerSignupForm,
    CustomerSocialForm,
    ForgotStartForm,
    NewEmailForm,
    NewPasswordForm,
    NewPhoneForm,
    NewUsernameForm,
)
from .models import Customer, VerificationCode
from .views import storefront


def _home(request):
    return reverse("storefront:home", args=[request.business.slug])


def _safe_next(request):
    target = request.POST.get("next") or request.GET.get("next") or ""
    ok = url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    return target if ok and target.startswith("/") else ""


WHY = {
    "wishlist": "Log in or sign up to save items to your wishlist.",
    "notifications": "Log in or sign up to get notifications.",
}


def _why(request):
    key = request.GET.get("why") or request.POST.get("why") or ""
    return key if key in WHY else ""


def _url(request, name):
    return reverse(f"storefront:{name}", args=[request.business.slug])


SOCIAL_KEY = "shopper_social_prompt"


def _finish_setup(request, customer):
    """A new shopper is all set: welcome email, then the optional social pop-up on the homepage."""
    shopper_emails.send_welcome_email(request, customer)
    request.session[SOCIAL_KEY] = customer.pk


@storefront
@never_cache
def customer_signup(request, business):
    if request.customer:
        return redirect(_home(request))
    form = CustomerSignupForm(request.POST or None, business=business)
    if request.method == "POST" and form.is_valid():
        customer = form.save()
        shoppers.login(request, customer)
        _finish_setup(request, customer)
        messages.success(request, f"Welcome, {customer.full_name}! Your account is ready.")
        return redirect(_safe_next(request) or _home(request))
    return render(
        request,
        "shop/customer_signup.html",
        {"form": form, "next": _safe_next(request), "why": _why(request), "notice": WHY.get(_why(request))},
    )


@storefront
@never_cache
def customer_login(request, business):
    if request.customer:
        return redirect(_home(request))
    form = CustomerLoginForm(request.POST or None, business=business)
    throttled = request.method == "POST" and _login_failures(request) >= LOGIN_FAILS
    if throttled:
        form = CustomerLoginForm(business=business)  # not even checked: no more password guesses for now
    elif request.method == "POST" and not form.is_valid():
        _count_login_failure(request)
    if not throttled and request.method == "POST" and form.is_valid():
        shoppers.login(request, form.customer)
        if not form.customer.profile_complete:  # older account: finish the profile first
            return redirect(_url(request, "customer_complete") + _next_qs(request))
        messages.success(request, f"Welcome back, {form.customer.full_name}!")
        return redirect(_safe_next(request) or _home(request))
    return render(
        request,
        "shop/customer_login.html",
        {"form": form, "throttled": throttled, "next": _safe_next(request), "why": _why(request), "notice": WHY.get(_why(request))},
    )


LOGIN_FAILS, LOGIN_WINDOW = 15, 10 * 60  # wrong tries per visitor address before a short pause


def _login_failures(request):
    return cache.get(f"rl:shopper_login:{ratelimit.client_id(request)}", 0)


def _count_login_failure(request):
    key = f"rl:shopper_login:{ratelimit.client_id(request)}"
    cache.add(key, 0, LOGIN_WINDOW)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, LOGIN_WINDOW)


def _next_qs(request):
    target = _safe_next(request)
    return f"?next={quote(target)}" if target else ""


@storefront
@never_cache
def customer_complete(request, business):
    """The set-up pop-up. Required, and cannot be closed, until every detail is filled in."""
    customer = request.customer
    if not customer:
        return redirect(_url(request, "customer_login"))
    if customer.profile_complete:
        return redirect(_safe_next(request) or _home(request))
    first_time = not customer.welcome_sent
    form = CustomerCompleteForm(
        request.POST or None, business=business, customer=customer,
        initial={f: getattr(customer, f) for f in
                 ("full_name", "username", "phone", "street", "barangay", "city", "province")},
    )
    if request.method == "POST" and form.is_valid():
        customer = form.save()
        if first_time:
            _finish_setup(request, customer)
            messages.success(request, f"Welcome, {customer.full_name}! Your account is ready.")
        else:
            messages.success(request, "Thank you! Your account details are complete.")
        return redirect(_safe_next(request) or _home(request))
    return render(request, "shop/customer_complete.html",
                  {"form": form, "customer": customer, "next": _safe_next(request),
                   "first_time": first_time})


@storefront
@require_POST
def customer_logout(request, business):
    if request.customer:
        shoppers.logout(request, business)
        messages.info(request, "You are logged out.")
    return redirect(_home(request))


@storefront
@never_cache
def customer_account(request, business):
    """Settings > Account Details. Username and contact number are shown but not editable here."""
    if not request.customer:
        return redirect(f"{_url(request, 'customer_login')}?next={request.path}")
    customer = request.customer
    fields = ("full_name", "street", "barangay", "city", "province", "messenger")
    form = CustomerProfileForm(
        request.POST or None, business=business, customer=customer,
        initial={**{f: getattr(customer, f) for f in fields},
                 "messenger": facebook_url(customer.messenger) if customer.messenger else ""},
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Your details were saved.")
        return redirect(_url(request, "customer_account"))
    orders = customer.orders.order_by("-created_at")
    return render(request, "shop/customer_account.html",
                  {"customer": customer, "form": form, "recent_orders": orders[:3], "tab": "details",
                   "order_count": orders.count(), "wish_count": customer.wishlist_items.count()})


# ----------------------------------------------------------------------------- Settings > Account Credentials

UNLOCK_SECONDS = 10 * 60  # after typing the current password, this long to type the new value
SECTIONS = ("username", "email", "phone", "password")


def _unlock_get(request, customer, what):
    data = request.session.get("cred_unlock", {})
    stamp = data.get(f"{customer.pk}:{what}")
    return bool(stamp) and time.time() - stamp < UNLOCK_SECONDS


def _unlock_set(request, customer, what):
    data = dict(request.session.get("cred_unlock", {}))
    data[f"{customer.pk}:{what}"] = time.time()
    request.session["cred_unlock"] = data


def _unlock_clear(request, customer, what):
    data = dict(request.session.get("cred_unlock", {}))
    if data.pop(f"{customer.pk}:{what}", None) is not None:
        request.session["cred_unlock"] = data


def _flash_result(request, result, ok_text=""):
    """Show a Result as a message. A development-only code is flagged so nobody thinks it was texted."""
    if not result.ok:
        messages.error(request, result.message)
        return False
    text = result.message or ok_text
    if result.dev:
        text += " (Development only: texting is not connected, so the code was printed in the server window, not sent.)"
    messages.success(request, text)
    return True


def _credential_forms(business, customer, data=None, bound=None):
    """One fresh form per step. Only the step that was just submitted is filled in (to show its errors)."""
    def pick(name, cls, **kw):
        return cls(data if bound == name else None, **kw)

    return {
        "username_pw": pick("username_pw", CurrentPasswordForm),
        "username_new": pick("username_new", NewUsernameForm, business=business, customer=customer),
        "email_code": pick("email_code", CodeForm),
        "email_new": pick("email_new", NewEmailForm, business=business, customer=customer),
        "phone_code": pick("phone_code", CodeForm),
        "phone_new": pick("phone_new", NewPhoneForm, customer=customer),
        "password_pw": pick("password_pw", CurrentPasswordForm),
        "password_new": pick("password_new", NewPasswordForm, customer=customer),
        "forgot_code": pick("forgot_code", CodeForm),
        "forgot_new": pick("forgot_new", NewPasswordForm, customer=customer),
    }


def _credentials_context(request, customer, forms, open_section=""):
    P = VerificationCode.Purpose
    opened = open_section or request.GET.get("open", "")
    opened = "password" if opened == "forgot" else (opened if opened in SECTIONS else "")
    flash = []
    if opened:  # the messages belong inside the pop-up, so take them away from the page toasts
        flash = [{"level": m.level_tag, "text": str(m)} for m in messages.get_messages(request)]
    return {
        "customer": customer, "tab": "credentials", "forms": forms,
        "open": opened, "flash": flash, "messages": [] if opened else messages.get_messages(request),  # no page toast twice
        "done": request.GET.get("done") == "1" and bool(flash),
        "username_unlocked": _unlock_get(request, customer, "username"),
        "password_unlocked": _unlock_get(request, customer, "password"),
        "email_code_sent": credentials.live_code(customer, P.CHANGE_EMAIL) is not None,
        "email_verified": credentials.verified_code(customer, P.CHANGE_EMAIL) is not None,
        "phone_code_sent": credentials.live_code(customer, P.CHANGE_PHONE) is not None,
        "phone_verified": credentials.verified_code(customer, P.CHANGE_PHONE) is not None,
        "forgot_code_sent": credentials.live_code(customer, P.FORGOT_PASSWORD) is not None,
        "forgot_verified": credentials.verified_code(customer, P.FORGOT_PASSWORD) is not None,
        "masked_email": credentials.mask_email(customer.email),
        "masked_phone": credentials.mask_phone(customer.phone),
        "history": customer.credential_changes.all()[:8],
    }


@storefront
@never_cache
def customer_credentials(request, business):
    if not request.customer:
        return redirect(f"{_url(request, 'customer_login')}?next={request.path}")
    customer = request.customer
    if request.method != "POST":
        return render(request, "shop/customer_credentials.html",
                      _credentials_context(request, customer, _credential_forms(business, customer)))

    action = request.POST.get("action", "")
    section = action.split("_")[0] if action.split("_")[0] in SECTIONS + ("forgot",) else ""
    P = VerificationCode.Purpose
    back = f"{_url(request, 'customer_credentials')}?open={section}"
    finished = f"{_url(request, 'customer_credentials')}?open={section}&done=1"  # the pop-up shows the result

    def failed(form_name, forms=None):
        forms = _credential_forms(business, customer, request.POST, bound=form_name)
        return render(request, "shop/customer_credentials.html",
                      _credentials_context(request, customer, forms, section))

    # ---- send / ask for a code (nothing to type yet)
    if action in ("email_send", "phone_send", "forgot_send"):
        purpose = {"email_send": P.CHANGE_EMAIL, "phone_send": P.CHANGE_PHONE, "forgot_send": P.FORGOT_PASSWORD}[action]
        _flash_result(request, credentials.issue_code(customer, purpose))
        return redirect(back)

    # ---- check a typed code
    if action in ("email_verify", "phone_verify", "forgot_verify"):
        purpose = {"email_verify": P.CHANGE_EMAIL, "phone_verify": P.CHANGE_PHONE, "forgot_verify": P.FORGOT_PASSWORD}[action]
        form = CodeForm(request.POST)
        if not form.is_valid():
            return failed(f"{section}_code")
        result = credentials.check_code(customer, purpose, form.cleaned_data["code"])
        if not result:
            messages.error(request, result.message)
            return redirect(back)
        messages.success(request, "Code accepted.")
        return redirect(back)

    # ---- current password first (username, password)
    if action in ("username_unlock", "password_unlock"):
        form = CurrentPasswordForm(request.POST)
        if not form.is_valid():
            return failed(f"{section}_pw")
        result = credentials.check_current_password(customer, form.cleaned_data["current_password"])
        if not result:
            messages.error(request, result.message)
            return redirect(back)
        _unlock_set(request, customer, section)
        messages.success(request, "Password confirmed.")
        return redirect(back)

    # ---- the new value
    if action == "username_save":
        if not _unlock_get(request, customer, "username"):
            messages.error(request, "Please type your current password first.")
            return redirect(back)
        form = NewUsernameForm(request.POST, business=business, customer=customer)
        if not form.is_valid():
            return failed("username_new")
        credentials.change_username(customer, form.cleaned_data["new_username"])
        _unlock_clear(request, customer, "username")
        messages.success(request, "Your username was changed. Use it the next time you log in.")
        return redirect(finished)

    if action == "email_save":
        row = credentials.verified_code(customer, P.CHANGE_EMAIL)
        if row is None:
            messages.error(request, "Please enter the verification code first.")
            return redirect(back)
        form = NewEmailForm(request.POST, business=business, customer=customer)
        if not form.is_valid():
            return failed("email_new")
        credentials.use_code(row)
        told = credentials.change_email(customer, form.cleaned_data["new_email"])
        messages.success(request, "Your email address was changed." + (
            " We sent a message to the new address to tell them." if told else
            " We could not send the message to the new address, but the change is saved."))
        return redirect(finished)

    if action == "phone_save":
        row = credentials.verified_code(customer, P.CHANGE_PHONE)
        if row is None:
            messages.error(request, "Please enter the verification code first.")
            return redirect(back)
        form = NewPhoneForm(request.POST, customer=customer)
        if not form.is_valid():
            return failed("phone_new")
        credentials.use_code(row)
        told = credentials.change_phone(customer, form.cleaned_data["new_phone"])
        if told and not told.dev:
            messages.success(request, "Your contact number was changed. We texted the new number to tell them.")
        elif told:
            messages.success(request, "Your contact number was changed. (Development only: texting is not connected, so the message was printed in the server window.)")
        else:
            messages.warning(request, "Your contact number was changed, but we could not text the new number: " + told.message)
        return redirect(finished)

    if action == "password_save":
        if not _unlock_get(request, customer, "password"):
            messages.error(request, "Please type your current password first.")
            return redirect(back)
        form = NewPasswordForm(request.POST, customer=customer)
        if not form.is_valid():
            return failed("password_new")
        credentials.change_password(customer, form.cleaned_data["new_password"])
        _unlock_clear(request, customer, "password")
        messages.success(request, "Your password was changed. Use it the next time you log in.")
        return redirect(finished)

    if action == "forgot_save":
        row = credentials.verified_code(customer, P.FORGOT_PASSWORD)
        if row is None:
            messages.error(request, "Please enter the verification code first.")
            return redirect(back)
        form = NewPasswordForm(request.POST, customer=customer)
        if not form.is_valid():
            return failed("forgot_new")
        credentials.use_code(row)
        credentials.change_password(customer, form.cleaned_data["new_password"])
        messages.success(request, "Your password was changed. Use it the next time you log in.")
        return redirect(f"{_url(request, 'customer_credentials')}?open=password&done=1")

    return redirect(_url(request, "customer_credentials"))


# ----------------------------------------------------------------------------- Forgot password (logged out)

FORGOT_SESSION = "forgot_ident"


@storefront
@never_cache
def customer_forgot(request, business):
    """Reset a password from the login page: identify, type the emailed code, then set a new password.

    The page never says whether an account exists: the same words are shown either way."""
    if request.customer:
        return redirect(_url(request, "customer_credentials") + "?open=password")
    P = VerificationCode.Purpose
    ident = request.session.get(FORGOT_SESSION, "")
    customer = credentials.find_customer(business, ident) if ident else None
    verified = bool(customer) and credentials.verified_code(customer, P.FORGOT_PASSWORD) is not None
    action = request.POST.get("action", "") if request.method == "POST" else ""
    start_form, code_form = ForgotStartForm(), CodeForm()
    new_form = NewPasswordForm(customer=customer or Customer())

    if action == "start":
        start_form = ForgotStartForm(request.POST)
        if ratelimit.too_many(request, f"forgot:{business.pk}", 8, 15 * 60):
            messages.error(request, "Too many tries. Please wait about 15 minutes.")
        elif start_form.is_valid():
            ident = start_form.cleaned_data["identifier"].strip().lower()
            found = credentials.find_customer(business, ident)
            if found is not None and found.email:
                credentials.issue_code(found, P.FORGOT_PASSWORD)  # rate limits quietly: same page either way
            request.session[FORGOT_SESSION] = ident
            messages.info(request, "If an account matches, we sent a 6-digit code to its email. It expires in 10 minutes.")
            return redirect(_url(request, "customer_forgot"))
    elif action == "verify" and ident:
        code_form = CodeForm(request.POST)
        if code_form.is_valid():
            if customer is None:  # no such account: say exactly what a wrong code says
                messages.error(request, "That code is not right, or it has expired.")
            else:
                result = credentials.check_code(customer, P.FORGOT_PASSWORD, code_form.cleaned_data["code"])
                if result:
                    messages.success(request, "Code accepted. Now choose a new password.")
                else:
                    messages.error(request, result.message)
            return redirect(_url(request, "customer_forgot"))
    elif action == "save" and ident and customer is not None:
        new_form = NewPasswordForm(request.POST, customer=customer)
        row = credentials.verified_code(customer, P.FORGOT_PASSWORD)
        if row is None:
            messages.error(request, "Please enter the verification code first.")
            return redirect(_url(request, "customer_forgot"))
        if new_form.is_valid():
            credentials.use_code(row)
            credentials.change_password(customer, new_form.cleaned_data["new_password"])
            request.session.pop(FORGOT_SESSION, None)
            messages.success(request, "Your password was changed. Log in with your new password.")
            return redirect(_url(request, "customer_login"))
    elif action == "restart":
        request.session.pop(FORGOT_SESSION, None)
        return redirect(_url(request, "customer_forgot"))

    return render(request, "shop/customer_forgot.html", {
        "stage": "password" if verified else ("code" if ident else "start"), "ident": ident,
        "start_form": start_form, "code_form": code_form, "new_form": new_form,
    })


# ----------------------------------------------------------------------------- Settings > Preferences

# (field, title, description). Messenger only appears when the store has Messenger connected.
PREFERENCES = [
    ("pref_order_email", "Order updates by email", "Emails when your order is received, ready to confirm, packed or on its way."),
    ("pref_order_sms", "Order updates by text message", "Texts about your orders, sent to your contact number."),
    ("pref_order_messenger", "Order updates on Facebook Messenger", "Order updates sent to your Messenger."),
    ("pref_news", "Promotions and new products", "Emails about sales, promos and new items in the store."),
]


def _visible_preferences():
    return [p for p in PREFERENCES if p[0] != "pref_order_messenger" or channels.meta_configured()]


@storefront
@never_cache
def customer_preferences(request, business):
    """Each switch saves the moment it is toggled (no Save button). Plain forms still work without JavaScript."""
    if not request.customer:
        return redirect(f"{_url(request, 'customer_login')}?next={request.path}")
    customer = request.customer
    allowed = {p[0] for p in _visible_preferences()}
    if request.method == "POST":
        wants_json = request.headers.get("x-requested-with") == "XMLHttpRequest"
        if wants_json:
            name, value = request.POST.get("name", ""), request.POST.get("value", "")
            if name not in allowed or value not in ("on", "off"):
                return JsonResponse({"ok": False, "error": "Unknown setting."}, status=400)
            setattr(customer, name, value == "on")
            customer.save(update_fields=[name])
            return JsonResponse({"ok": True, "name": name, "on": value == "on"})
        for name in allowed:  # no JavaScript: the whole form is sent
            setattr(customer, name, name in request.POST)
        customer.save(update_fields=sorted(allowed))
        messages.success(request, "Your preferences were saved.")
        return redirect(_url(request, "customer_preferences"))
    rows = [{"name": n, "title": t, "text": d, "on": getattr(customer, n)} for n, t, d in _visible_preferences()]
    return render(request, "shop/customer_preferences.html", {"customer": customer, "tab": "preferences", "rows": rows})


@storefront
@require_POST
def customer_social(request, business):
    """Save the Messenger/Facebook @username typed in the optional social pop-up."""
    customer = request.customer
    if not customer:
        return redirect(_url(request, "customer_login"))
    form = CustomerSocialForm(request.POST)
    if form.is_valid():
        customer.messenger = form.cleaned_data["messenger"]
        customer.save(update_fields=["messenger"])
        messages.success(request, "Thank you! Your Facebook @username was saved.")
    else:
        messages.error(request, " ".join(form.errors.get("messenger", ["Please check the link."])))
    return redirect(_home(request))


@storefront
@never_cache
def google_start(request, business):
    """Send a shopper to Google (handled by django-allauth; see accounts/sso.py)."""
    from accounts.sso import start_customer

    return start_customer(request, business)
