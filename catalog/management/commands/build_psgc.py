"""Rebuild catalog/data/psgc.json, the offline address lists, from a PSA PSGC release.

The shipped file is built from the Philippine Statistics Authority's Philippine Standard
Geographic Code (PSGC), 2025 Q2 release, as packaged in the npm module "@jobuntux/psgc"
(MIT licence): `npm pack @jobuntux/psgc`, unpack it, then

    python manage.py build_psgc path/to/package/data/2025-2Q

Nothing here runs while the site is serving pages. The shopper's dropdowns read the built file.
"""

import json
import re
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

OUT = Path(__file__).resolve().parents[2] / "data" / "psgc.json"

METRO_MANILA = "Metro Manila"
SGA = "Special Geographic Area (BARMM)"

# PSGC lists these cities as if they were provinces of their own ("highly urbanized" cities, and
# Isabela City, which belongs to Region IX). Shoppers write the province they sit in, so each one
# is filed under it.
HOST_PROVINCE = {
    "301": "Pampanga", "302": "Negros Occidental", "303": "Benguet", "304": "Agusan del Norte",
    "305": "Misamis Oriental", "306": "Cebu", "307": "Davao del Sur", "308": "South Cotabato",
    "309": "Lanao del Norte", "310": "Iloilo", "311": "Cebu", "312": "Quezon", "313": "Cebu",
    "314": "Zambales", "315": "Palawan", "316": "Leyte", "317": "Zamboanga del Sur",
    "901": "Basilan",
}
NCR_REGION = "13"
MANILA_PROV = "806"  # City of Manila, whose 16 districts PSGC lists as separate towns
SGA_PROV = "999"


def clean(text):
    return " ".join((text or "").split())


def town_order(name):
    """Sort "City of Imus" among the I's, as a shopper looks for it."""
    return re.sub(r"^city of ", "", name.casefold())


def natural(text):
    return [int(p) if p.isdigit() else p.casefold() for p in re.split(r"(\d+)", text)]


class Command(BaseCommand):
    help = "Build catalog/data/psgc.json from a PSGC data folder (provinces/muncities/barangays .json)."

    def add_arguments(self, parser):
        parser.add_argument("source", help="Folder holding provinces.json, muncities.json, barangays.json")

    def handle(self, *args, source, **options):
        src = Path(source)
        try:
            provinces = json.loads((src / "provinces.json").read_text(encoding="utf-8"))
            muncities = json.loads((src / "muncities.json").read_text(encoding="utf-8"))
            barangays = json.loads((src / "barangays.json").read_text(encoding="utf-8"))
        except OSError as exc:
            raise CommandError(f"Cannot read the PSGC files in {src}: {exc}")

        real = {p["provCode"]: clean(p["provName"]) for p in provinces if p["cityClass"] != "HUC"}
        brgy_by_town = {}
        for b in barangays:
            brgy_by_town.setdefault(b["munCityCode"], []).append(clean(b["brgyName"]))

        tree = {}  # province -> city -> [barangays]

        def add(province, city, names):
            bucket = tree.setdefault(province, {}).setdefault(city, [])
            bucket.extend(n for n in names if n)

        for m in muncities:
            code, prov, region = m["munCityCode"], m["provCode"], m["regCode"]
            name = clean(m["munCityName"])
            names = brgy_by_town.get(code, [])
            if region == NCR_REGION:
                # Metro Manila has no provinces. Manila's districts are folded into City of Manila.
                city = "City of Manila" if prov == MANILA_PROV else name
                add(METRO_MANILA, city, names)
            elif prov == SGA_PROV:
                add(SGA, name, names)
            elif prov in HOST_PROVINCE:
                add(HOST_PROVINCE[prov], name, names)
            elif prov in real:
                add(real[prov], name, names)
            else:
                raise CommandError(f"Town {name} ({code}) has an unknown province code {prov}")

        out = {"source": "PSA Philippine Standard Geographic Code (PSGC), 2025 Q2", "provinces": []}
        for prov in sorted(tree, key=lambda s: s.casefold()):
            towns = []
            for city in sorted(tree[prov], key=town_order):
                seen, names = set(), []
                for n in sorted(tree[prov][city], key=natural):
                    if n.casefold() not in seen:
                        seen.add(n.casefold())
                        names.append(n)
                towns.append({"name": city, "barangays": names})
            out["provinces"].append({"name": prov, "cities": towns})
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        n_city = sum(len(p["cities"]) for p in out["provinces"])
        n_brgy = sum(len(c["barangays"]) for p in out["provinces"] for c in p["cities"])
        self.stdout.write(f"Wrote {OUT}: {len(out['provinces'])} provinces, {n_city} cities and "
                          f"municipalities, {n_brgy} barangays.")
