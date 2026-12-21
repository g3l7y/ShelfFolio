import re

from django import forms
from django.contrib.auth.password_validation import validate_password

from . import credentials, shoppers
from .address_forms import AddressFields
from .models import Customer

USERNAME_RE = re.compile(r"[a-z0-9._-]{3,30}")


def clean_name(value, label="name"):
    name = " ".join((value or "").split())
    if not name:
        raise forms.ValidationError(f"Enter your {label}.")
    return name


def split_name(full_name):
    """'Maria Clara Cruz' -> ('Maria Clara', 'Cruz'): the last word is the last name."""
    parts = (full_name or "").split()
    if len(parts) < 2:
        return (parts[0] if parts else ""), ""
    return " ".join(parts[:-1]), parts[-1]


def clean_phone_number(value, required=True):
    number = " ".join((value or "").split())
    if not number:
        if required:
            raise forms.ValidationError("Enter your contact number.")
        return ""
    digits = re.sub(r"\D", "", number)
    if not re.fullmatch(r"[0-9+()\-\s]+", number) or not 7 <= len(digits) <= 15:
        raise forms.ValidationError("Enter a valid mobile number, for example 0917 123 4567.")
    return number


class AddressMixin(AddressFields):
    """The address boxes. House no. and street are typed; province, city and barangay are picked
    from linked dropdowns (see address_forms.py) and all four are needed."""

    street = forms.CharField(label="House no. and street", max_length=200)

    def clean_street(self):
        value = " ".join((self.cleaned_data.get("street") or "").split())
        if not value:
            raise forms.ValidationError("Enter your house number and street.")
        return value

    def clean(self):
        data = super().clean()
        self.clean_address(data)
        return data


class ProfileBase(AddressMixin):
    """Name, username, contact number and address, shared by sign-up, set-up and My Account."""

    first_name = forms.CharField(label="First name", max_length=60)
    last_name = forms.CharField(label="Last name", max_length=60)
    username = forms.CharField(
        label="Username",
        max_length=30,
        help_text="3 to 30 letters, numbers, dots, dashes or underscores. You log in with this.",
    )
    phone = forms.CharField(label="Contact number", max_length=40)
    field_order = ["first_name", "last_name", "username", "email", "password", "confirm_password", "phone",
                   "street", "province", "city", "barangay"]

    def __init__(self, *args, business, customer=None, **kwargs):
        self.business = business
        self.customer = customer  # the account being edited, if any
        super().__init__(*args, **kwargs)
        if not self.is_bound and self.initial.get("full_name") and "first_name" not in self.initial:
            first, last = split_name(self.initial["full_name"])  # accounts made with one name box
            self.initial = {**self.initial, "first_name": first, "last_name": last}
        for field in self.fields.values():
            if not isinstance(field.widget, forms.Select):  # the address dropdowns style themselves
                field.widget.attrs["class"] = "form-control"
        auto = {"first_name": "given-name", "last_name": "family-name", "username": "username", "email": "email", "phone": "tel",
                "street": "address-line1", "barangay": "off", "city": "off", "province": "off", "password": "new-password",
                "confirm_password": "new-password"}
        for name, value in auto.items():
            if name in self.fields:
                self.fields[name].widget.attrs["autocomplete"] = value

    def clean_first_name(self):
        return clean_name(self.cleaned_data["first_name"], "first name")

    def clean_last_name(self):
        return clean_name(self.cleaned_data["last_name"], "last name")

    def clean(self):
        data = super().clean()
        if data.get("first_name") and data.get("last_name"):
            data["full_name"] = f"{data['first_name']} {data['last_name']}"  # what is stored and shown
        return data

    def clean_username(self):
        username = (self.cleaned_data["username"] or "").strip().lower()
        if not USERNAME_RE.fullmatch(username):
            raise forms.ValidationError(
                "Use 3 to 30 letters, numbers, dots, dashes or underscores (no spaces or @)."
            )
        taken = Customer.objects.filter(business=self.business, username=username)
        if self.customer is not None:
            taken = taken.exclude(pk=self.customer.pk)
        if taken.exists():
            raise forms.ValidationError("That username is taken at this store. Try another one.")
        return username

    def clean_phone(self):
        return clean_phone_number(self.cleaned_data["phone"])

    def check_passwords(self, data):
        password, confirm = data.get("password"), data.get("confirm_password")
        if password and confirm and password != confirm:
            self.add_error("confirm_password", "The two passwords do not match.")
        elif password:
            try:
                validate_password(password)
            except forms.ValidationError as exc:
                self.add_error("password", exc)


class PasswordFields(forms.Form):
    password = forms.CharField(label="Password", widget=forms.PasswordInput, strip=False)
    confirm_password = forms.CharField(
        label="Confirm password", widget=forms.PasswordInput, strip=False
    )


class CustomerSignupForm(PasswordFields, ProfileBase):
    email = forms.EmailField(label="Email address")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        # Only this store's shoppers count: the same email may have an account at another store.
        if Customer.objects.filter(business=self.business, email__iexact=email).exists():
            raise forms.ValidationError(
                "An account with this email already exists at this store. Log in instead."
            )
        return email

    def clean(self):
        data = super().clean()
        self.check_passwords(data)
        return data

    def save(self):
        data = self.cleaned_data
        customer = Customer(
            business=self.business,
            email=data["email"],
            username=data["username"],
            full_name=data["full_name"],
            phone=data["phone"],
            street=data["street"],
            barangay=data["barangay"],
            city=data["city"],
            province=data["province"],
        )
        customer.set_password(data["password"])
        customer.save()
        return customer


class CustomerCompleteForm(ProfileBase):
    """The set-up pop-up: for Google sign-ups and for older accounts with missing details.

    A password is asked for only when the account has none (Google sign-ups).
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.needs_password = not self.customer.has_password
        if self.needs_password:
            self.fields["password"] = forms.CharField(
                label="Password", widget=forms.PasswordInput(attrs={"class": "form-control",
                "autocomplete": "new-password"}), strip=False)
            self.fields["confirm_password"] = forms.CharField(
                label="Confirm password", widget=forms.PasswordInput(attrs={"class": "form-control",
                "autocomplete": "new-password"}), strip=False)
            self.order_fields(self.field_order)

    def clean(self):
        data = super().clean()
        if self.needs_password:
            self.check_passwords(data)
        return data

    def save(self):
        data = self.cleaned_data
        customer = self.customer
        for name in ("full_name", "username", "phone", "street", "barangay", "city", "province"):
            setattr(customer, name, data[name])
        if self.needs_password:
            customer.set_password(data["password"])
        customer.save()
        return customer


class CustomerProfileForm(ProfileBase):
    """Settings > Account Details: name, address and Facebook link.

    Username, email and contact number are NOT editable here. They are changed, with proof it is
    really the shopper, under Account Credentials (catalog/credentials.py)."""

    username = None  # removing a declared field: read-only on this page
    phone = None
    messenger = forms.CharField(label="Facebook / Messenger profile link", max_length=300, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["messenger"].label_hint = "Optional. So the store can contact you about your orders."
        self.fields["messenger"].widget.attrs.update(
            {"class": "form-control", "placeholder": "https://www.facebook.com/your.name",
             "inputmode": "url", "autocomplete": "off"})
        self.fields["messenger"].help_text = (
            "Optional. Open your Facebook profile, copy the link and paste it here, "
            "so the store can message you about orders.")

    def clean_messenger(self):
        from accounts.handles import clean_profile_link

        return clean_profile_link(self.cleaned_data["messenger"])

    def save(self):
        data = self.cleaned_data
        for name in ("full_name", "street", "barangay", "city", "province", "messenger"):
            setattr(self.customer, name, data[name])
        self.customer.save(update_fields=["full_name", "street", "barangay", "city", "province", "messenger"])
        return self.customer


class CustomerSocialForm(forms.Form):
    """The optional 'connect your social media' pop-up: a Facebook profile link."""

    messenger = forms.CharField(max_length=300, required=True)

    def clean_messenger(self):
        from accounts.handles import clean_profile_link

        value = clean_profile_link(self.cleaned_data["messenger"])
        if not value:
            raise forms.ValidationError("Paste the link to your Facebook profile, or close this window.")
        return value


class CustomerLoginForm(forms.Form):
    """Shoppers sign in with their username OR email, and the password they made at THIS store."""

    username = forms.CharField(label="Username or email", widget=forms.TextInput(attrs={"autofocus": True}))
    password = forms.CharField(label="Password", widget=forms.PasswordInput, strip=False)

    def __init__(self, *args, business, **kwargs):
        self.business = business
        self.customer = None
        super().__init__(*args, **kwargs)
        self.fields["username"].widget.attrs.update(
            {"class": "form-control", "autocomplete": "username", "autocapitalize": "none"}
        )
        self.fields["password"].widget.attrs.update(
            {"class": "form-control", "autocomplete": "current-password"}
        )

    def clean(self):
        data = super().clean()
        if data.get("username") and data.get("password"):
            self.customer = shoppers.authenticate(self.business, data["username"], data["password"])
            if self.customer is None:
                # Only when they clearly know an OLD username, email or password of an account
                # do we say what changed (and how long ago). See credentials.explain_old_login.
                hint = credentials.explain_old_login(self.business, data["username"], data["password"])
                raise forms.ValidationError(
                    hint
                    or "Wrong username, email or password for this store. If you signed up at a different "
                    "store, create an account here first.",
                    code="changed_credential" if hint else "invalid_login",
                )
        return data

    def get_user(self):  # name kept for the view
        return self.customer


# ----------------------------------------------------------------------------- credential changes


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


class NewUsernameForm(forms.Form):
    new_username = forms.CharField(
        label="New username", max_length=30,
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "off", "autocapitalize": "none"}),
    )

    def __init__(self, *args, business, customer, **kwargs):
        self.business, self.customer = business, customer
        super().__init__(*args, **kwargs)

    def clean_new_username(self):
        username = (self.cleaned_data["new_username"] or "").strip().lower()
        if not USERNAME_RE.fullmatch(username):
            raise forms.ValidationError("Use 3 to 30 letters, numbers, dots, dashes or underscores (no spaces or @).")
        if username == self.customer.username:
            raise forms.ValidationError("That is already your username.")
        if Customer.objects.filter(business=self.business, username=username).exclude(pk=self.customer.pk).exists():
            raise forms.ValidationError("That username is taken at this store. Try another one.")
        return username


class NewEmailForm(forms.Form):
    new_email = forms.EmailField(
        label="New email address",
        widget=forms.EmailInput(attrs={"class": "form-control", "autocomplete": "off"}),
    )

    def __init__(self, *args, business, customer, **kwargs):
        self.business, self.customer = business, customer
        super().__init__(*args, **kwargs)

    def clean_new_email(self):
        email = self.cleaned_data["new_email"].strip().lower()
        if email == self.customer.email:
            raise forms.ValidationError("That is already your email.")
        if Customer.objects.filter(business=self.business, email__iexact=email).exclude(pk=self.customer.pk).exists():
            raise forms.ValidationError("Another account at this store already uses this email.")
        return email


class NewPhoneForm(forms.Form):
    new_phone = forms.CharField(
        label="New contact number", max_length=40,
        widget=forms.TextInput(attrs={"class": "form-control", "inputmode": "tel", "autocomplete": "off"}),
    )

    def __init__(self, *args, customer, **kwargs):
        self.customer = customer
        super().__init__(*args, **kwargs)

    def clean_new_phone(self):
        number = clean_phone_number(self.cleaned_data["new_phone"])
        if re.sub(r"\D", "", number) == re.sub(r"\D", "", self.customer.phone or ""):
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

    def __init__(self, *args, customer, **kwargs):
        self.customer = customer
        super().__init__(*args, **kwargs)

    def clean(self):
        data = super().clean()
        new, confirm = data.get("new_password"), data.get("confirm_password")
        if new and confirm and new != confirm:
            self.add_error("confirm_password", "The two passwords do not match.")
        elif new:
            try:
                validate_password(new)
            except forms.ValidationError as exc:
                self.add_error("new_password", exc)
            if self.customer.has_password and self.customer.check_password(new):
                self.add_error("new_password", "Choose a password you are not using now.")
        return data


class ForgotStartForm(forms.Form):
    identifier = forms.CharField(
        label="Username or email",
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "username", "autocapitalize": "none"}),
    )
