"""The shared address boxes: Province, City or municipality, Barangay as linked dropdowns.

Used by sign-up, the account set-up pop-up, My Account and checkout, so they all behave the same:
the city list holds only the chosen province's cities, the barangay list only the chosen city's
barangays, and the server checks the three really belong together (the lists are in
catalog/psgc.py).

Old shoppers have typed addresses. Whatever part of one matches the lists is picked for them; the
rest is left empty and `address_needs_repick` is True so the page can ask them to choose again.
"""

from django import forms
from django.urls import reverse

from . import psgc

LEVELS = ("province", "city", "barangay")
PROMPTS = {"province": "Select province", "city": "Select city or municipality",
           "barangay": "Select barangay"}
WAITING = {"city": "Select a province first", "barangay": "Select a city first"}


def _select(level):
    return forms.Select(attrs={"class": "form-select", "data-psgc": level})


class AddressFields(forms.Form):
    """Province, city and barangay as dependent dropdowns. Whether they are required is up to the form."""

    province = forms.CharField(label="Province", required=False, widget=_select("province"))
    city = forms.CharField(label="City or municipality", required=False, widget=_select("city"))
    barangay = forms.CharField(label="Barangay", required=False, widget=_select("barangay"))

    address_needs_repick = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._setup_address()

    def _setup_address(self):
        source = self.data if self.is_bound else self.initial
        raw = {level: (source.get(level) or "") for level in LEVELS}
        picked, _errors = psgc.resolve(**raw)
        if not self.is_bound:
            self.initial = dict(self.initial)
            for level in LEVELS:
                self.initial[level] = picked.get(level, "")
            self.address_needs_repick = any(raw[level].strip() and level not in picked for level in LEVELS)
        province, town = picked.get("province"), picked.get("city")
        options = {
            "province": psgc.provinces(),
            "city": psgc.cities(province) if province else [],
            "barangay": psgc.barangays(province, town) if town else [],
        }
        enabled = {"province": True, "city": bool(province), "barangay": bool(town)}
        for level in LEVELS:
            field = self.fields[level]
            prompt = PROMPTS[level] if enabled[level] else WAITING[level]
            field.widget.choices = [("", prompt)] + [(name, name) for name in options[level]]
            field.widget.attrs["data-prompt"] = PROMPTS[level]
            field.widget.attrs["data-waiting"] = WAITING.get(level, "")
            if not enabled[level]:
                field.widget.attrs["disabled"] = "disabled"
            else:
                field.widget.attrs.pop("disabled", None)
        self.fields["province"].widget.attrs["data-cities-url"] = reverse("psgc_cities")
        self.fields["city"].widget.attrs["data-barangays-url"] = reverse("psgc_barangays")

    def clean_address(self, data, required=True):
        """Check the three dropdowns agree, and store their official spelling in `data`."""
        picked, errors = psgc.resolve(data.get("province", ""), data.get("city", ""),
                                      data.get("barangay", ""))
        if required:
            blank = {"province": "Choose your province.",
                     "city": "Choose your city or municipality.",
                     "barangay": "Choose your barangay."}
            for level, message in blank.items():
                if not (data.get(level) or "").strip() and level not in errors:
                    errors[level] = message
        for level, message in errors.items():
            self.add_error(level, message)
        for level, value in picked.items():
            if level not in errors:
                data[level] = value
        return not errors
