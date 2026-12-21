"""Forgot password for business owners (logged out). Owner-only: no shopper code or table is touched.

Three stages kept in the session: type who you are, type the emailed code, choose a new password.
The page never says whether an account exists: the same words are shown either way."""

from django import forms
from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache

from orders import ratelimit

from . import owner_credentials as creds
from .models import OwnerVerificationCode
from .settings_forms import CodeForm, NewPasswordForm

SESSION_KEY = "owner_forgot_ident"
PURPOSE = OwnerVerificationCode.Purpose.FORGOT_PASSWORD
SENT = "If an account matches, we sent a 6-digit code to its email. It expires in 10 minutes."
BAD_CODE = "That code is not right, or it has expired."


class OwnerForgotStartForm(forms.Form):
    identifier = forms.CharField(
        label="Email, username or business name", max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "username",
                                      "autocapitalize": "none", "autofocus": True}),
    )


@never_cache
def owner_forgot(request):
    if request.user.is_authenticated:
        return redirect("owner:account_credentials")
    ident = request.session.get(SESSION_KEY, "")
    business = creds.find_business(ident) if ident else None
    verified = business is not None and creds.verified_code(business, PURPOSE) is not None
    action = request.POST.get("action", "") if request.method == "POST" else ""
    start_form, code_form = OwnerForgotStartForm(), CodeForm()
    new_form = NewPasswordForm(user=business.owner if business else None)

    if action == "start":
        start_form = OwnerForgotStartForm(request.POST)
        if ratelimit.too_many(request, "owner-forgot", 8, 15 * 60):
            messages.error(request, "Too many tries. Please wait about 15 minutes.")
        elif start_form.is_valid():
            ident = " ".join(start_form.cleaned_data["identifier"].split())
            found = creds.find_business(ident)
            if found is not None and found.owner_id and creds.current_email(found):
                creds.issue_code(found, PURPOSE)  # rate limits quietly: same page either way
            request.session[SESSION_KEY] = ident
            messages.info(request, SENT)
            return redirect("owner:forgot")
    elif action == "verify" and ident:
        code_form = CodeForm(request.POST)
        if code_form.is_valid():
            if business is None:
                messages.error(request, BAD_CODE)
            else:
                result = creds.check_code(business, PURPOSE, code_form.cleaned_data["code"])
                if result:
                    messages.success(request, "Code accepted. Now choose a new password.")
                else:
                    messages.error(request, BAD_CODE)  # wrong, expired and unknown accounts read the same
            return redirect("owner:forgot")
    elif action == "save" and ident and business is not None:
        new_form = NewPasswordForm(request.POST, user=business.owner)
        row = creds.verified_code(business, PURPOSE)
        if row is None:
            messages.error(request, "Please enter the verification code first.")
            return redirect("owner:forgot")
        if new_form.is_valid():
            creds.use_code(row)
            creds.change_password(business, new_form.cleaned_data["new_password"])
            request.session.pop(SESSION_KEY, None)
            messages.success(request, "Your password was changed. Log in with your new password.")
            return redirect("owner:login")
    elif action == "restart":
        request.session.pop(SESSION_KEY, None)
        return redirect("owner:forgot")

    return render(request, "owner/forgot.html", {
        "stage": "password" if verified else ("code" if ident else "start"), "ident": ident,
        "start_form": start_form, "code_form": code_form, "new_form": new_form,
    })
