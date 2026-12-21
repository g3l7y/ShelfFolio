"""The owner's Account section: Account Details, Account Credentials and Preferences.

Built like the shopper Settings (side tabs, pop-up flows), but with owner-only code and tables.
Nothing here reads or writes a shopper `Customer`.
"""

import time

from django.contrib import messages
from django.db import transaction
from django.contrib.auth import update_session_auth_hash
from django.shortcuts import redirect, render
from django.urls import reverse

from catalog.models import Business
from dashboard.forms import ShopOptionsForm
from dashboard.permissions import owner_required
from orders import channels, services
from orders.forms import OrderSettingsForm
from orders.models import MessagingContact, OrderSettings

from . import owner_credentials as creds
from .models import OwnerVerificationCode
from .settings_forms import (
    AccountDetailsForm,
    CodeForm,
    CurrentPasswordForm,
    NewBusinessNameForm,
    NewEmailForm,
    NewPasswordForm,
    NewPhoneForm,
)

P = OwnerVerificationCode.Purpose
UNLOCK_SECONDS = 10 * 60  # after typing the current password, this long to type the new value
SECTIONS = ("name", "email", "phone", "password")
UNLOCK_KEY = "owner_cred_unlock"


# ----------------------------------------------------------------------------- Account Details


@owner_required
def account_details(request):
    business = request.business
    form = AccountDetailsForm(request.POST or None, instance=business)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Your details were saved.")
        return redirect("owner:account_details")
    return render(request, "owner/account_details.html", {"form": form, "business": business, "tab": "details"})


# ----------------------------------------------------------------------------- Account Credentials


def _unlock_get(request, business, what):
    stamp = request.session.get(UNLOCK_KEY, {}).get(f"{business.pk}:{what}")
    return bool(stamp) and time.time() - stamp < UNLOCK_SECONDS


def _unlock_set(request, business, what):
    data = dict(request.session.get(UNLOCK_KEY, {}))
    data[f"{business.pk}:{what}"] = time.time()
    request.session[UNLOCK_KEY] = data


def _unlock_clear(request, business, what):
    data = dict(request.session.get(UNLOCK_KEY, {}))
    if data.pop(f"{business.pk}:{what}", None) is not None:
        request.session[UNLOCK_KEY] = data


def _own_business(request):
    """The business this login OWNS. A login that owns none (for example a superuser looking after
    the original store) has no credentials of its own to change here."""
    return Business.objects.filter(owner=request.user).select_related("owner").first()


def _forms(business, data=None, bound=None):
    """One fresh form per step. Only the step that was just submitted is filled in (to show its errors)."""
    def pick(name, cls, **kw):
        return cls(data if bound == name else None, **kw)

    user = business.owner
    return {
        "name_pw": pick("name_pw", CurrentPasswordForm),
        "name_new": pick("name_new", NewBusinessNameForm, business=business),
        "email_code": pick("email_code", CodeForm),
        "email_new": pick("email_new", NewEmailForm, business=business),
        "phone_code": pick("phone_code", CodeForm),
        "phone_new": pick("phone_new", NewPhoneForm, business=business),
        "password_pw": pick("password_pw", CurrentPasswordForm),
        "password_new": pick("password_new", NewPasswordForm, user=user),
        "forgot_code": pick("forgot_code", CodeForm),
        "forgot_new": pick("forgot_new", NewPasswordForm, user=user),
    }


def _flash_result(request, result):
    if not result.ok:
        messages.error(request, result.message)
        return False
    messages.success(request, result.message)
    return True


def _context(request, business, forms, open_section=""):
    opened = open_section or request.GET.get("open", "")
    opened = "password" if opened == "forgot" else (opened if opened in SECTIONS else "")
    flash = []
    if opened:  # the messages belong inside the pop-up, so take them away from the page
        flash = [{"level": m.level_tag, "text": str(m)} for m in messages.get_messages(request)]
    return {
        "business": business, "tab": "credentials", "forms": forms,
        "open": opened, "flash": flash, "messages": [] if opened else messages.get_messages(request),
        "done": request.GET.get("done") == "1" and bool(flash),
        "name_unlocked": _unlock_get(request, business, "name"),
        "password_unlocked": _unlock_get(request, business, "password"),
        "email_code_sent": creds.live_code(business, P.CHANGE_EMAIL) is not None,
        "email_verified": creds.verified_code(business, P.CHANGE_EMAIL) is not None,
        "phone_code_sent": creds.live_code(business, P.CHANGE_PHONE) is not None,
        "phone_verified": creds.verified_code(business, P.CHANGE_PHONE) is not None,
        "forgot_code_sent": creds.live_code(business, P.FORGOT_PASSWORD) is not None,
        "forgot_verified": creds.verified_code(business, P.FORGOT_PASSWORD) is not None,
        "masked_email": creds.mask_email(creds.current_email(business)),
        "history": business.credential_changes.all()[:8],
    }


@owner_required
def account_credentials(request):
    business = _own_business(request)
    if business is None:
        messages.error(request, "This login does not own a business account, so it has no credentials to change here.")
        return redirect("owner:account_details")
    url = reverse("owner:account_credentials")
    if request.method != "POST":
        return render(request, "owner/account_credentials.html", _context(request, business, _forms(business)))

    action = request.POST.get("action", "")
    head = action.split("_")[0]
    section = head if head in SECTIONS + ("forgot",) else ""
    back = f"{url}?open={section}"
    finished = f"{url}?open={section}&done=1"  # the pop-up shows the result

    def failed(form_name):
        forms = _forms(business, request.POST, bound=form_name)
        return render(request, "owner/account_credentials.html", _context(request, business, forms, section))

    # ---- ask for a code
    if action in ("email_send", "phone_send", "forgot_send"):
        purpose = {"email_send": P.CHANGE_EMAIL, "phone_send": P.CHANGE_PHONE, "forgot_send": P.FORGOT_PASSWORD}[action]
        _flash_result(request, creds.issue_code(business, purpose))
        return redirect(back)

    # ---- check a typed code
    if action in ("email_verify", "phone_verify", "forgot_verify"):
        purpose = {"email_verify": P.CHANGE_EMAIL, "phone_verify": P.CHANGE_PHONE, "forgot_verify": P.FORGOT_PASSWORD}[action]
        form = CodeForm(request.POST)
        if not form.is_valid():
            return failed(f"{section}_code")
        result = creds.check_code(business, purpose, form.cleaned_data["code"])
        if not result:
            messages.error(request, result.message)
        else:
            messages.success(request, "Code accepted.")
        return redirect(back)

    # ---- current password first (business name, password)
    if action in ("name_unlock", "password_unlock"):
        form = CurrentPasswordForm(request.POST)
        if not form.is_valid():
            return failed(f"{section}_pw")
        result = creds.check_current_password(business, form.cleaned_data["current_password"])
        if not result:
            messages.error(request, result.message)
            return redirect(back)
        _unlock_set(request, business, section)
        messages.success(request, "Password confirmed.")
        return redirect(back)

    # ---- the new value
    if action == "name_save":
        if not _unlock_get(request, business, "name"):
            messages.error(request, "Please type your current password first.")
            return redirect(back)
        form = NewBusinessNameForm(request.POST, business=business)
        if not form.is_valid():
            return failed("name_new")
        creds.change_business_name(business, form.cleaned_data["new_name"])
        _unlock_clear(request, business, "name")
        messages.success(request, "Your business name was changed. Use it the next time you log in.")
        return redirect(finished)

    if action == "email_save":
        row = creds.verified_code(business, P.CHANGE_EMAIL)
        if row is None:
            messages.error(request, "Please enter the verification code first.")
            return redirect(back)
        form = NewEmailForm(request.POST, business=business)
        if not form.is_valid():
            return failed("email_new")
        creds.use_code(row)
        told = creds.change_email(business, form.cleaned_data["new_email"])
        messages.success(request, "Your email address was changed." + (
            " We sent a message to the new address to tell them." if told else
            " We could not send the message to the new address, but the change is saved."))
        return redirect(finished)

    if action == "phone_save":
        row = creds.verified_code(business, P.CHANGE_PHONE)
        if row is None:
            messages.error(request, "Please enter the verification code first.")
            return redirect(back)
        form = NewPhoneForm(request.POST, business=business)
        if not form.is_valid():
            return failed("phone_new")
        creds.use_code(row)
        way = creds.change_phone(business, form.cleaned_data["new_phone"])
        if way == "sms":
            messages.success(request, "Your contact number was changed. We texted the new number to tell them.")
        elif way == "email":
            messages.success(request, "Your contact number was changed. Text messages are not available right now, so we told you by email instead.")
        else:
            messages.warning(request, "Your contact number was changed, but we could not send a message about it (text and email were both unavailable).")
        return redirect(finished)

    if action in ("password_save", "forgot_save"):
        forgot = action == "forgot_save"
        row = None
        if forgot:
            row = creds.verified_code(business, P.FORGOT_PASSWORD)
            if row is None:
                messages.error(request, "Please enter the verification code first.")
                return redirect(back)
        elif not _unlock_get(request, business, "password"):
            messages.error(request, "Please type your current password first.")
            return redirect(back)
        form = NewPasswordForm(request.POST, user=business.owner)
        if not form.is_valid():
            return failed("forgot_new" if forgot else "password_new")
        with transaction.atomic():
            if row is not None:
                creds.use_code(row)
            creds.change_password(business, form.cleaned_data["new_password"])
        _unlock_clear(request, business, "password")
        update_session_auth_hash(request, business.owner)  # stay logged in on this device
        messages.success(request, "Your password was changed. Use it the next time you log in.")
        return redirect(f"{url}?open=password&done=1")

    return redirect(url)


# ----------------------------------------------------------------------------- Preferences


@owner_required
def account_preferences(request):
    """The old 'Order settings' and 'Prices & selling' pages in one place, as grouped cards."""
    business = request.business
    obj = OrderSettings.for_business(business)
    form = OrderSettingsForm(request.POST or None, instance=obj)
    shop_form = ShopOptionsForm(request.POST or None, instance=business)
    if request.method == "POST":
        ok_order, ok_shop = form.is_valid(), shop_form.is_valid()  # check both so every error shows
        if ok_order and ok_shop:
            form.save()
            shop_form.save()
            messages.success(request, "Preferences saved.")
            return redirect("owner:account_preferences")
    sms = channels.status("sms")
    rows = [
        (form["notify_email"], form["notify_email_to"], channels.email_status(), None, False),
        (form["notify_sms"], form["notify_sms_to"], sms, None, False),
    ]
    if channels.meta_configured():  # the Meta (Page + developer app) rows only show when you set them up
        msg = channels.status("messenger")
        links = services.link_urls(settings_obj=obj)
        contacts = {c.channel for c in MessagingContact.objects.filter(business=business, audience="owner")}
        rows += [
            (form["notify_messenger"], form["messenger_handle"], msg, links.get("messenger"), "messenger" in contacts),
        ]
    rows = [{"flag": f, "field": fl, "state": st[0], "note": st[1], "link": ln, "linked": lk,
             "code": obj.link_code or obj.ensure_link_code()} for f, fl, st, ln, lk in rows]
    return render(request, "owner/account_preferences.html", {
        "tab": "preferences", "form": form, "shop_form": shop_form, "rows": rows,
        "plain": [form[n] for n in ("local_areas", "local_fee", "local_estimate", "outside_fee", "outside_estimate", "pickup_estimate")],
        "pickup_fields": [form[n] for n in ("pickup_address", "pickup_hours", "pickup_notes")],
        "email_state": channels.email_status(),
        "any_errors": bool(form.errors or shop_form.errors),
    })
