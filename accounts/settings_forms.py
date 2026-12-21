"""Forms of the owner's Account section (Account Details and Account Credentials pop-ups)."""

import re

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password

from catalog.models import Business

from .forms import clean_business_name, clean_contact_number
from .handles import clean_profile_link


class AccountDetailsForm(forms.ModelForm):
    """Account Details: the business's contact links stay editable. The business name, email and
    contact number are read-only here (they are changed under Account Credentials), except that an
    older account that has no email or number yet may add it once."""

    contact_number = forms.CharField(label="Contact number", max_length=40, required=False)
    email = forms.EmailField(label="Email", max_length=150, required=False)

    class Meta:
        model = Business
        fields = ["facebook_page", "headline", "intro", "open_hours", "business_type", "business_type_other"]
        labels = {
            "facebook_page": "Facebook / Messenger profile link",
            "headline": "Home page headline",
            "intro": "Home page introduction",
            "open_hours": "Opening hours",
            "business_type": "Business type",
            "business_type_other": "If Others, please specify",
        }
        widgets = {"intro": forms.Textarea(attrs={"rows": 3})}
        help_texts = {
            "headline": "The big line at the top of your store. Blank shows \"Shop\" and your business name.",
            "intro": "One or two sentences under the headline.",
            "open_hours": "Shown at the bottom of your store, for example 8am-6pm.",
            "facebook_page": "Paste your Facebook profile or page link. It powers both your Facebook and Messenger buttons.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        business = self.instance
        for field in self.fields.values():
            field.required = False
            field.widget.attrs["class"] = "form-control"
        self.fields["facebook_page"].widget.attrs["placeholder"] = "https://www.facebook.com/your.page"
        self.fields["business_type"].widget.attrs["class"] = "form-select"
        self.add_contact = not business.contact_number
        self.add_email = not business.email
        if not self.add_contact:
            del self.fields["contact_number"]
        if not self.add_email:
            del self.fields["email"]

    def clean(self):
        data = super().clean()
        for name in ("headline", "intro", "open_hours", "business_type", "business_type_other"):
            if self.add_prefix(name) not in self.data:
                data[name] = getattr(self.instance, name)
            elif name != "business_type":
                data[name] = " ".join(data.get(name, "").split())
        data["business_type"] = data.get("business_type") or self.instance.business_type
        return data

    def clean_facebook_page(self):
        return clean_profile_link(self.cleaned_data["facebook_page"])

    def clean_contact_number(self):
        value = self.cleaned_data["contact_number"]
        return clean_contact_number(value) if value.strip() else ""

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if email and _email_taken(email, self.instance):
            raise forms.ValidationError("Another account already uses this email.")
        return email

    def save(self, commit=True):
        business = super().save(commit=False)
        data = self.cleaned_data
        if data.get("contact_number"):
            business.contact_number = data["contact_number"]
        if data.get("email"):
            business.email = data["email"]
            if business.owner_id and not business.owner.email:
                business.owner.email = data["email"]  # login name is unchanged
                business.owner.save(update_fields=["email"])
        if commit:
            business.save()
        return business


def _email_taken(email, business):
    """True when this email belongs to another owner login or another business."""
    User = get_user_model()
    users = User.objects.filter(email__iexact=email) | User.objects.filter(username__iexact=email)
    if business.owner_id:
        users = users.exclude(pk=business.owner_id)
    return users.exists() or Business.objects.filter(email__iexact=email).exclude(pk=business.pk).exists()


class CurrentPasswordForm(forms.Form):
    current_password = forms.CharField(
        label="Current password", strip=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "current-password"}),
    )


class CodeForm(forms.Form):
    code = forms.CharField(
        label="6-digit code", max_length=12,
        widget=forms.TextInput(attrs={"class": "form-control", "inputmode": "numeric", "autocomplete": "one-time-code",
                                      "placeholder": "123456", "maxlength": "12"}),
    )


class NewBusinessNameForm(forms.Form):
    new_name = forms.CharField(
        label="New business name", max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "off"}),
    )

    def __init__(self, *args, business, **kwargs):
        self.business = business
        super().__init__(*args, **kwargs)

    def clean_new_name(self):
        name = clean_business_name(self.cleaned_data["new_name"], exclude=self.business)
        if name.lower() == self.business.name.lower() and name == self.business.name:
            raise forms.ValidationError("That is already your business name.")
        User = get_user_model()
        # the name is also a login name, so it must not collide with another owner's login
        if User.objects.filter(username__iexact=name).exclude(pk=self.business.owner_id or 0).exists():
            raise forms.ValidationError("This business name is already taken. Try a different one.")
        return name


class NewEmailForm(forms.Form):
    new_email = forms.EmailField(
        label="New email address",
        widget=forms.EmailInput(attrs={"class": "form-control", "autocomplete": "off"}),
    )

    def __init__(self, *args, business, **kwargs):
        self.business = business
        super().__init__(*args, **kwargs)

    def clean_new_email(self):
        email = self.cleaned_data["new_email"].strip().lower()
        if email == (self.business.email or "").lower():
            raise forms.ValidationError("That is already your email.")
        if _email_taken(email, self.business):
            raise forms.ValidationError("Another account already uses this email.")
        return email


class NewPhoneForm(forms.Form):
    new_phone = forms.CharField(
        label="New contact number", max_length=40,
        widget=forms.TextInput(attrs={"class": "form-control", "inputmode": "tel", "autocomplete": "off"}),
    )

    def __init__(self, *args, business, **kwargs):
        self.business = business
        super().__init__(*args, **kwargs)

    def clean_new_phone(self):
        number = clean_contact_number(self.cleaned_data["new_phone"])
        if re.sub(r"\D", "", number) == re.sub(r"\D", "", self.business.contact_number or ""):
            raise forms.ValidationError("That is already your contact number.")
        return number


class NewPasswordForm(forms.Form):
    new_password = forms.CharField(
        label="New password", strip=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}),
    )
    confirm_password = forms.CharField(
        label="Confirm new password", strip=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}),
    )

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean(self):
        data = super().clean()
        new, confirm = data.get("new_password"), data.get("confirm_password")
        if new and confirm and new != confirm:
            self.add_error("confirm_password", "The two passwords do not match.")
        elif new:
            try:
                validate_password(new, user=self.user)
            except forms.ValidationError as exc:
                self.add_error("new_password", exc)
            if self.user.has_usable_password() and self.user.check_password(new):
                self.add_error("new_password", "Choose a password you are not using now.")
        return data
