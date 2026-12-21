"""The storefront templates a business can choose from.

"classic" is the original Emel James Store storefront. The other two use the same page layout
with a different look (colours), so the owner can already pick and publish.
New templates: add an entry here and styles for `sf-theme-<key>` in static/css/site.css.
"""

STOREFRONT_TEMPLATES = {
    "classic": {
        "name": "Classic",
        "description": "Archive style: olive, cream and slate paper tabs with a thin gold line.",
        "accent": "#7d7b63",
        "dark": False,
    },
    "fresh": {
        "name": "Fresh",
        "description": "Same layout in soft greens. Good for food and wellness.",
        "accent": "#198754",
        "dark": False,
    },
    "midnight": {
        "name": "Midnight",
        "description": "Same layout in a dark theme that makes product pictures stand out.",
        "accent": "#6ea8fe",
        "dark": True,
    },
}
DEFAULT_TEMPLATE = "classic"


def template_choices():
    return [(key, info["name"], info) for key, info in STOREFRONT_TEMPLATES.items()]


def is_valid_template(key):
    return key in STOREFRONT_TEMPLATES
