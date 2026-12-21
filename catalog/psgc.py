"""Philippine addresses: province, city or municipality, barangay.

The lists are the Philippine Statistics Authority's PSGC (2025 Q2), bundled in
catalog/data/psgc.json, so nothing here calls an outside service. See the build_psgc command.

- "Metro Manila" is offered as a province. PSGC has no provinces there, only cities, and City of
  Manila's districts are folded into City of Manila (its barangays are numbered across them).
- Cities that PSGC files as their own province (Cebu City, Davao City, Baguio ...) are listed under
  the province they sit in, as people write them.
- The BARMM Special Geographic Area has no province yet, so it is listed as its own entry.
"""

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data" / "psgc.json"

PROVINCE_ALIASES = {
    "ncr": "Metro Manila",
    "national capital region": "Metro Manila",
    "metro manila ncr": "Metro Manila",
    "manila": "Metro Manila",
}


def norm(text):
    """Lower case, no accents, no 'City of' / 'City' words: 'Dasmariñas City' == 'City of Dasmariñas'."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    text = re.sub(r"\bcity of\b|\bcity\b|\bmunicipality of\b|\bmunicipality\b", " ", text)
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def _plain(text):
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


class _Places:
    def __init__(self, raw):
        self.source = raw["source"]
        self.provinces = [p["name"] for p in raw["provinces"]]
        self._cities = {p["name"]: [c["name"] for c in p["cities"]] for p in raw["provinces"]}
        self._barangays = {(p["name"], c["name"]): c["barangays"]
                           for p in raw["provinces"] for c in p["cities"]}

    def cities(self, province):
        return self._cities.get(province, [])

    def barangays(self, province, city):
        return self._barangays.get((province, city), [])


@lru_cache(maxsize=1)
def places():
    return _Places(json.loads(DATA.read_text(encoding="utf-8")))


def provinces():
    return list(places().provinces)


def _match(value, options, loose=True):
    """The one option `value` names: exact (ignoring case, accents, spacing), else loosely."""
    key = _plain(value)
    if not key:
        return None
    for option in options:
        if _plain(option) == key:
            return option
    if loose:
        key = norm(value)
        hits = [o for o in options if key and norm(o) == key]
        if len(hits) == 1:
            return hits[0]
    return None


def find_province(value):
    p = places()
    alias = PROVINCE_ALIASES.get(_plain(value))
    return alias or _match(value, p.provinces, loose=False)


def find_city(province, value):
    return _match(value, places().cities(province)) if province else None


def find_barangay(province, city, value):
    return _match(value, places().barangays(province, city), loose=False) if province and city else None


def cities(province):
    """City and municipality names of a province (canonical name), or [] when it is unknown."""
    province = find_province(province)
    return list(places().cities(province)) if province else []


def barangays(province, city):
    province = find_province(province)
    city = find_city(province, city)
    return list(places().barangays(province, city)) if city else []


def resolve(province="", city="", barangay=""):
    """Match what was typed or picked against the lists, level by level.

    Returns (picked, errors). `picked` holds the official spelling of every level that matched;
    `errors` maps a level to why it did not (nothing is reported for a level left empty: the
    caller decides whether it is required). A level only matches inside the level above it, so a
    barangay from another city is an error even when the name exists somewhere else.
    """
    picked, errors = {}, {}
    prov = find_province(province) if (province or "").strip() else None
    if (province or "").strip() and not prov:
        errors["province"] = "Choose your province from the list."
    if prov:
        picked["province"] = prov
    town = None
    if (city or "").strip():
        if not prov:
            errors["city"] = "Choose your province first, then your city or municipality."
        else:
            town = find_city(prov, city)
            if town:
                picked["city"] = town
            else:
                errors["city"] = f"That city or municipality is not in {prov}. Choose one from the list."
    if (barangay or "").strip():
        if not town:
            if "city" not in errors:
                errors["barangay"] = "Choose your city or municipality first, then your barangay."
        else:
            hit = find_barangay(prov, town, barangay)
            if hit:
                picked["barangay"] = hit
            else:
                errors["barangay"] = f"That barangay is not in {town}. Choose one from the list."
    return picked, errors
