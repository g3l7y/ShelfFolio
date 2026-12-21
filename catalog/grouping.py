"""Decides which price-list names belong to the same product, and which brand they have.

Example: the names
    BOND PAPER LONG (BONUS) #16 / BOND PAPER SHORT COPY ONE #20 / A4 BOND PAPER HARD COPY
become ONE product "BOND PAPER" whose variants are "LONG (BONUS) #16", "SHORT COPY ONE #20"
and "A4 HARD COPY". Brands (from brands.txt) are kept apart: "HBW BALLPEN 2000" and
"HBW BALLPEN 9801" become the product "HBW BALLPEN" (brand HBW) with variants "2000" and "9801".

The rules are deliberately simple and visible so the owner can understand and correct them:
  1. Brand words (brands.txt) are taken out and stored as the product's brand.
  2. Size / number / colour / bracket words are taken out and become the variant name.
  3. Names left with the same core words are one product (only if two or more names share it).
  4. A single distinctive first word shared by several names (ACEITE ..., BIGEN ...) also groups
     them, but only when that word is never used elsewhere in the middle of another name.
  5. A name that matches nothing else is left exactly as written.
"""

import os
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from django.conf import settings

TOKEN_RE = re.compile(r"\([^)]*\)|\S+")
WITH_WORDS = {"W/", "WITH", "W/OUT", "W/O", "WITHOUT"}
SEPARATORS = {"/", "-", "&", ",", "x", "X"}
CONNECTORS = {"OR", "AND", "/", "-", "&", ","}

# Words that describe size, quality or pack style: they become part of the variant name.
QUALIFIERS = set(
    """LONG SHORT BIG SMALL MEDIUM LARGE JUMBO MINI TINY XL XXL NEW ORIGINAL ORDINARY ASSORTED
    CLASSIC PLAIN THICK THIN FINE BROAD SOFT HARD SIZE JR GLOSSY ANY EXTRA AA AAA TRIAL
    HOT""".split()
)
# Colour words only count as variant words when they are not the first word of the name.
COLORS = set(
    """WHITE BLACK RED YELLOW GREEN BLUE BROWN GOLD SILVER GREY GRAY PINK LAVENDER ORANGE DARK
    LIGHT TRICOLOR COLOR COLORS COLORED CHESTNUT NATURAL""".split()
)
UNITS = set("""LVS PTS PCS ML GMS GRAMS GRAM ONZ KILO METER YD MM CM GSM PLY PAGES WHOLE""".split())


def norm(text):
    return re.sub(r"[^A-Z0-9]", "", text.upper())


@lru_cache(maxsize=4)
def load_brands(path=None):
    """Returns {normalized spelling: (canonical name, only-when-not-first-word)}."""
    path = Path(path) if path else Path(settings.BASE_DIR) / "brands.txt"
    brands = {}
    if not path.exists():
        return brands
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        names = [n.strip() for n in line.split("|")]
        trailing = names[0].endswith("*")
        canonical = names[0].rstrip("*").strip()
        for name in names:
            key = norm(name.rstrip("*"))
            if key:
                brands[key] = (canonical, trailing)
    return brands


@dataclass
class Split:
    brand: str | None
    core: str
    option: str
    brands_seen: tuple


def _strip_edges(tokens):
    tokens = list(tokens)
    while tokens and tokens[0] in CONNECTORS:
        tokens.pop(0)
    while tokens and tokens[-1] in CONNECTORS:
        tokens.pop()
    return tokens


def split_name(name, brands=None):
    brands = load_brands() if brands is None else brands
    tokens = TOKEN_RE.findall(name)
    kept, removed, hits = [], [], []  # removed: (text, is_brand)
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.startswith("("):
            parts = [p for p in re.split(r"[/,]", tok[1:-1]) if p.strip()]
            found_parts = [brands.get(norm(p)) for p in parts]
            for found in found_parts:
                if found and not (found[1] and i == 0):
                    hits.append(found[0])
            # a bracket holding only brand names, e.g. "(BONUS)", is dropped when the brand is kept
            only_brands = bool(parts) and all(found_parts)
            removed.append((tok, only_brands))
            i += 1
            continue
        matched = False
        for length in (3, 2, 1):
            chunk = tokens[i : i + length]
            if len(chunk) < length or any(c.startswith("(") for c in chunk):
                continue
            found = brands.get(norm("".join(chunk)))
            if found and not (found[1] and i == 0):
                hits.append(found[0])
                removed.append((" ".join(chunk), True))
                i += length
                matched = True
                break
        if matched:
            continue
        key = norm(tok)
        if tok in SEPARATORS:
            removed.append((tok, False))
        elif tok.upper() in WITH_WORDS:
            removed.append((" ".join(tokens[i : i + 2]), False))
            i += 1
        elif re.search(r"\d", tok) or key in UNITS or key in QUALIFIERS:
            removed.append((tok, False))
        elif key in COLORS and (kept or hits):
            removed.append((tok, False))
        else:
            kept.append(tok)
        i += 1

    distinct = tuple(dict.fromkeys(hits))
    brand = distinct[0] if len(distinct) == 1 else None
    option_tokens = [t for t, is_brand in removed if not (is_brand and brand)]
    option = " ".join(_strip_edges(option_tokens))
    option = re.sub(r"(\s*/\s*){2,}", " / ", option).strip()
    core = " ".join(_strip_edges(kept))
    return Split(brand, core, option, distinct)


def plan_groups(items, brands=None):
    """items: iterable of (category, source_name).

    Returns {(category, source_name): (product_name, brand, variant_name)}.
    """
    brands = load_brands() if brands is None else brands
    items = sorted(set(items))
    splits = {item: split_name(item[1], brands) for item in items}

    # words that appear in the middle of some name (so they are not a distinctive first word)
    non_first = set()
    for _, name in items:
        for tok in TOKEN_RE.findall(name)[1:]:
            if not tok.startswith("("):
                non_first.add(norm(tok))

    # step 1: same brand + same core words
    groups = defaultdict(list)
    for item in items:
        s = splits[item]
        groups[(item[0], s.brand, s.core)].append(item)

    plan = {}
    consumed = set()

    # step 2: distinctive first word shared by several different cores (unbranded only)
    first_word = defaultdict(set)
    for cat, brand, core in groups:
        if brand is None and core:
            first = core.split()[0]
            if len(first) >= 4 and norm(first) not in non_first and norm(first) not in brands:
                first_word[(cat, first)].add(core)
    for (cat, first), cores in first_word.items():
        if len(cores) < 2:
            continue
        # product name = the words all these cores start with (at least the first word)
        shared = os.path.commonprefix([c.split() for c in cores])
        name = " ".join(shared) or first
        for core in cores:
            remainder = core[len(name) :].strip()
            for item in groups[(cat, None, core)]:
                option = " ".join(p for p in (remainder, splits[item].option) if p)
                plan[item] = (name, None, option)
                consumed.add(item)

    # step 3: everything else
    for (_cat, brand, core), members in groups.items():
        members = [m for m in members if m not in consumed]
        if not members:
            continue
        mergeable = len(members) >= 2 and (core or brand)
        for item in members:
            if mergeable:
                name = " ".join(p for p in (brand, core) if p)
                plan[item] = (name, brand, splits[item].option)
            else:
                # leave the name exactly as written; only record the brand
                plan[item] = (item[1], splits[item].brand, "")

    # a lone name that ended up sharing its group name with others keeps its words as a variant
    return plan


def _read_fix_lines():
    path = Path(settings.BASE_DIR) / "category_fixes.txt"
    if not path.exists():
        return []
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "|" in line:
            left, right = (part.strip() for part in line.split("|", 1))
            lines.append((left, right))
    return lines


def load_category_fixes():
    """Item lines of category_fixes.txt: 'NAME IN PRICE LIST | CORRECT CATEGORY'."""
    return {left.upper(): r for left, r in _read_fix_lines() if not left.startswith("@")}


def load_category_renames():
    """Rename lines of category_fixes.txt: '@RENAME OLD CATEGORY | NEW CATEGORY'."""
    return {
        left[len("@RENAME") :].strip(): right
        for left, right in _read_fix_lines()
        if left.upper().startswith("@RENAME")
    }


def category_rename(name):
    return load_category_renames().get(name, name)


def category_fix(source_name, category):
    """Where an item really belongs: its price-list category (renamed if needed), or a fix."""
    return load_category_fixes().get(source_name.upper(), category_rename(category))
