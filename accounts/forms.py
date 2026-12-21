import re

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.db import transaction

from catalog.models import Business, unique_business_slug

from .handles import clean_profile_link
from dashboard.permissions import OWNER_GROUP


def clean_business_name(value, exclude=None):
    """Business names must be unique (ignoring capitals), because owners log in with them."""
    name = " ".join(value.split())
    if not name:
        raise forms.ValidationError("Enter your business name.")
    taken = Business.objects.filter(name__iexact=name)
    if exclude is not None:
        taken = taken.exclude(pk=exclude.pk)
    if taken.exists():
        raise forms.ValidationError("This business name is already taken. Try a different one.")
    return name


def clean_contact_number(value):
    number = " ".join(value.split())
    digits = re.sub(r"\D", "", number)
    if not re.fullmatch(r"[0-9+()\-\s]+", number) or not 7 <= len(digits) <= 15:
        raise forms.ValidationError("Enter a valid contact number, for example 0917 123 4567.")
    return number


class SignupForm(forms.Form):
    business_name = forms.CharField(label="Business name", max_length=150)
    email = forms.EmailField(label="Email")
    contact_number = forms.CharField(label="Contact number", max_length=40)
    password = forms.CharField(label="Password", widget=forms.PasswordInput, strip=False)
    confirm_password = forms.CharField(
        label="Confirm password", widget=forms.PasswordInput, strip=False
    )
    business_type = forms.ChoiceField(
        label="Business type",
        choices=Business.BusinessType.choices,
        widget=forms.RadioSelect,
    )
    business_type_other = forms.CharField(label="Please specify", max_length=100, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if name != "business_type":
                field.widget.attrs["class"] = "form-control"
        self.fields["business_type"].widget.attrs["class"] = "form-check-input"

    def clean_business_name(self):
        return clean_business_name(self.cleaned_data["business_name"])

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        User = get_user_model()
        if (
            User.objects.filter(username__iexact=email).exists()
            or User.objects.filter(email__iexact=email).exists()
        ):
            raise forms.ValidationError(
                "An account with this email already exists. Log in instead."
            )
        return email

    def clean_contact_number(self):
        return clean_contact_number(self.cleaned_data["contact_number"])

    def clean(self):
        data = super().clean()
        password, confirm = data.get("password"), data.get("confirm_password")
        if password and confirm and password != confirm:
            self.add_error("confirm_password", "The two passwords do not match.")
        elif password:
            try:
                validate_password(password)
            except forms.ValidationError as exc:
                self.add_error("password", exc)
        if data.get("business_type") == Business.BusinessType.OTHERS:
            other = " ".join((data.get("business_type_other") or "").split())
            if not other:
                self.add_error(
                    "business_type_other", "Please tell us what kind of business this is."
                )
            data["business_type_other"] = other
        else:
            data["business_type_other"] = ""
        return data

    @transaction.atomic
    def save(self):
        data = self.cleaned_data
        User = get_user_model()
        user = User.objects.create_user(
            username=data["email"], email=data["email"], password=data["password"]
        )
        group, _ = Group.objects.get_or_create(name=OWNER_GROUP)
        user.groups.add(group)
        return Business.objects.create(
            owner=user,
            name=data["business_name"],
            slug=unique_business_slug(data["business_name"]),
            email=data["email"],
            contact_number=data["contact_number"],
            business_type=data["business_type"],
            business_type_other=data["business_type_other"],
        )


class SocialSetupForm(forms.Form):
    """Shown right after a first Google sign-in: the details Google does not give us."""

    business_name = forms.CharField(label="Business name", max_length=150)
    contact_number = forms.CharField(label="Contact number", max_length=40)
    password = forms.CharField(label="Password", widget=forms.PasswordInput, strip=False)
    confirm_password = forms.CharField(
        label="Confirm password", widget=forms.PasswordInput, strip=False
    )

    def __init__(self, *args, user, business=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user, self.business = user, business
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"

    def clean_business_name(self):
        return clean_business_name(self.cleaned_data["business_name"], exclude=self.business)

    def clean_contact_number(self):
        return clean_contact_number(self.cleaned_data["contact_number"])

    def clean(self):
        data = super().clean()
        password, confirm = data.get("password"), data.get("confirm_password")
        if password and confirm and password != confirm:
            self.add_error("confirm_password", "The two passwords do not match.")
        elif password:
            try:
                validate_password(password, user=self.user)
            except forms.ValidationError as exc:
                self.add_error("password", exc)
        return data

    @transaction.atomic
    def save(self):
        data = self.cleaned_data
        self.user.set_password(data["password"])
        self.user.save(update_fields=["password"])
        business = self.business
        if business is None:
            business = Business(owner=self.user, email=self.user.email)
        business.name = data["business_name"]
        if not business.slug:
            business.slug = unique_business_slug(business.name)
        business.contact_number = data["contact_number"]
        business.save()
        return business


class OwnerDetailsForm(forms.Form):
    """Contact number and email for the owner. Older accounts start without them."""

    contact_number = forms.CharField(label="Contact number", max_length=40)
    email = forms.EmailField(label="Email address", max_length=150)

    def __init__(self, *args, business, **kwargs):
        initial = {"contact_number": business.contact_number, "email": business.email}
        super().__init__(*args, initial=initial, **kwargs)
        self.business = business
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"

    def clean_contact_number(self):
        return clean_contact_number(self.cleaned_data["contact_number"])

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        User = get_user_model()
        clash = User.objects.filter(email__iexact=email) | User.objects.filter(username__iexact=email)
        if clash.exclude(pk=self.business.owner_id).exists():
            raise forms.ValidationError("Another account already uses this email.")
        return email

    def save(self):
        business, data = self.business, self.cleaned_data
        business.contact_number = data["contact_number"]
        business.email = data["email"]
        business.save(update_fields=["contact_number", "email"])
        owner = business.owner
        if owner and owner.email != data["email"]:
            owner.email = data["email"]  # the username (their business name login) is unchanged
            owner.save(update_fields=["email"])


class SocialLinksForm(forms.ModelForm):
    """The owner's contact link: one Facebook profile link gives the Facebook and Messenger buttons."""

    class Meta:
        model = Business
        fields = ["facebook_page"]
        labels = {"facebook_page": "Facebook / Messenger profile link"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.required = False
            field.widget.attrs["class"] = "form-control"

    def clean_facebook_page(self):
        return clean_profile_link(self.cleaned_data["facebook_page"])
