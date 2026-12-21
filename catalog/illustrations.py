"""Our own simple illustrations of item types (pen, notebook, tape ...), drawn with Pillow.

These are NOT photos of the exact product, and they never carry logos or brand names.
The storefront labels them "Illustration".
"""

import re

from PIL import Image, ImageDraw

SIZE = 1200  # drawn large, then shrunk for smooth edges
INK = (52, 64, 84)
CATEGORY_TINT = [
    (233, 241, 252),
    (252, 240, 230),
    (234, 247, 238),
    (248, 236, 247),
    (252, 247, 223),
    (232, 246, 248),
]
ACCENTS = [
    (46, 125, 214),
    (226, 112, 52),
    (36, 160, 98),
    (170, 70, 170),
    (214, 160, 20),
    (30, 150, 170),
]

# first matching keyword wins; the order matters
KEYWORDS = [
    ("battery", ["BATTERY", "BULB", "EXTENSION", "FLASHLIGHT", "LIGHTER"]),
    ("tape", ["TAPE", "TWINE", "RIBBON"]),
    ("scissors", ["SCISSORS", "CUTTER", "PLIERS"]),
    ("razor", ["RAZOR", "SHAVER", "GILLETTE", "BLADE"]),
    ("pen", ["BALLPEN", "PEN", "MARKER", "HIGHLIGHTER", "BRUSH PEN", "PENTEL", "STAMP"]),
    ("pencil", ["PENCIL", "CRAYON", "CHALK", "SHARPENER", "ERASER", "COMPASS"]),
    ("ruler", ["RULER", "PROTRACTOR", "T-SQUARE", "MEASURE", "TRIANGLE"]),
    ("notebook", ["NOTEBOOK", "FILLER", "BOOK", "PAD", "DIARY", "PLANNER", "CARD", "FORM", "TAHI"]),
    ("folder", ["FOLDER", "ENVELOPE", "FASTENER", "BINDER", "CLIP", "FILE", "ID", "STAPLE"]),
    (
        "paper",
        ["PAPER", "CARTOLINA", "NEWSPRINT", "CERTIFICATE", "VELLUM", "BOARD", "CHART", "LABEL"],
    ),
    ("bag", ["BAG", "PLASTIC", "SACK", "POUCH", "GUANTES", "SOCK", "NET"]),
    (
        "spool",
        ["THREAD", "NEEDLE", "ZIPPER", "BUTTON", "GARTER", "YARN", "COTTON", "SEWING", "PIN"],
    ),
    ("gift", ["GIFT", "PARTY", "BALLOON", "TOY", "GAME", "PUZZLE", "BINGO", "STICKER", "WRAP"]),
    (
        "bottle",
        [
            "GLUE",
            "PASTE",
            "OIL",
            "ACEITE",
            "COLOGNE",
            "POWDER",
            "ALCOHOL",
            "INK",
            "PAINT",
            "LOTION",
            "SHAMPOO",
            "SOAP",
            "BABY",
            "SPRAY",
            "CREAM",
            "MASCARA",
            "LIPSTICK",
            "PERFUME",
            "DETERGENT",
            "WATER",
            "CLEANER",
            "POLISH",
            "VICKS",
            "BETADINE",
            "MEDICINE",
        ],
    ),
]


def pick_icon(name, category=""):
    words = re.findall(r"[A-Z0-9\-]+", f"{name}".upper())
    for icon, keys in KEYWORDS:
        if any(k in words or any(w.startswith(k) and len(k) >= 4 for w in words) for k in keys):
            return icon
    # fall back on the category
    cat = category.upper()
    if "PAPER" in cat:
        return "paper"
    if "NOTEBOOK" in cat or "BOOKS" in cat:
        return "notebook"
    if "PENS" in cat:
        return "pen"
    if "FOLDERS" in cat:
        return "folder"
    if "SEWING" in cat:
        return "spool"
    if "HEALTH" in cat or "GLUE" in cat:
        return "bottle"
    if "TOYS" in cat or "GIFTS" in cat:
        return "gift"
    if "PLASTICS" in cat:
        return "bag"
    return "box"


def _poly(d, pts, fill, outline=INK, w=14):
    d.polygon(pts, fill=fill, outline=outline, width=w)


def _rrect(d, box, r, fill, outline=INK, w=14):
    d.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=w)


def _draw_pen(d, c):
    _poly(d, [(330, 800), (800, 330), (870, 400), (400, 870)], c)
    _poly(d, [(330, 800), (400, 870), (300, 900)], (240, 220, 190))
    d.line([(760, 370), (830, 440)], fill=INK, width=14)
    d.line([(860, 300), (910, 250)], fill=INK, width=22)


def _draw_pencil(d, c):
    _poly(d, [(360, 780), (780, 360), (850, 430), (430, 850)], (250, 210, 80))
    _poly(d, [(360, 780), (430, 850), (290, 910)], (240, 215, 185))
    d.polygon([(318, 872), (290, 910), (330, 890)], fill=INK)
    _poly(d, [(780, 360), (850, 430), (900, 380), (830, 310)], c)
    _rrect(d, (810, 270, 940, 400), 20, (246, 175, 175))


def _draw_notebook(d, c):
    _rrect(d, (310, 230, 890, 970), 36, c)
    _rrect(d, (400, 330, 830, 500), 18, (255, 255, 255))
    for y in (580, 660, 740, 820):
        d.line([(400, y), (830, y)], fill=(255, 255, 255), width=16)
    for y in range(290, 950, 90):
        d.ellipse((290, y, 350, y + 56), fill=(255, 255, 255), outline=INK, width=10)


def _draw_folder(d, c):
    _poly(
        d, [(220, 400), (220, 320), (500, 320), (560, 400), (980, 400), (980, 900), (220, 900)], c
    )
    _poly(d, [(220, 480), (980, 480), (980, 900), (220, 900)], tuple(min(255, v + 40) for v in c))


def _draw_paper(d, c):
    for off, shade in ((60, (225, 230, 238)), (30, (240, 243, 248)), (0, (255, 255, 255))):
        _rrect(d, (300 + off, 220 - off // 2, 880 + off, 960 - off // 2), 18, shade)
    for y in (360, 440, 520, 600, 680):
        d.line([(380, y), (800, y)], fill=c, width=16)
    d.line([(380, 760), (640, 760)], fill=c, width=16)


def _draw_tape(d, c):
    d.ellipse((220, 300, 980, 900), fill=c, outline=INK, width=14)
    d.ellipse((410, 450, 790, 750), fill=(255, 255, 255), outline=INK, width=14)
    _poly(d, [(780, 700), (980, 830), (900, 900), (720, 800)], (245, 245, 245))


def _draw_scissors(d, c):
    d.ellipse((300, 640, 520, 860), outline=c, width=36)
    d.ellipse((680, 640, 900, 860), outline=c, width=36)
    _poly(d, [(480, 680), (860, 230), (900, 280), (560, 720)], (225, 230, 238))
    _poly(d, [(720, 680), (340, 230), (300, 280), (640, 720)], (205, 212, 224))
    d.ellipse((575, 520, 625, 570), fill=INK)


def _draw_razor(d, c):
    _rrect(d, (560, 520, 640, 980), 30, c)  # handle
    _rrect(d, (360, 330, 840, 540), 30, (205, 212, 224))  # head
    for x in range(410, 800, 70):
        d.line([(x, 380), (x, 490)], fill=INK, width=12)
    d.line([(380, 350), (820, 350)], fill=(255, 255, 255), width=10)


def _draw_bottle(d, c):
    _rrect(d, (480, 200, 720, 330), 18, (60, 70, 90))
    _rrect(d, (520, 320, 680, 420), 20, (255, 255, 255))
    _rrect(d, (360, 400, 840, 980), 80, c)
    _rrect(d, (430, 600, 770, 820), 26, (255, 255, 255))
    d.line([(470, 680), (730, 680)], fill=INK, width=14)
    d.line([(470, 740), (650, 740)], fill=INK, width=14)


def _draw_bag(d, c):
    _poly(d, [(300, 420), (900, 420), (960, 960), (240, 960)], c)
    d.arc((430, 220, 770, 560), 180, 360, fill=INK, width=26)
    d.line([(300, 500), (900, 500)], fill=(255, 255, 255), width=12)


def _draw_battery(d, c):
    _rrect(d, (440, 260, 760, 980), 40, c)
    _rrect(d, (520, 190, 680, 270), 14, (190, 196, 208))
    d.rectangle((440, 420, 760, 560), fill=(255, 255, 255), outline=INK, width=10)
    d.line([(560, 490), (640, 490)], fill=INK, width=18)
    d.line([(600, 450), (600, 530)], fill=INK, width=18)


def _draw_ruler(d, c):
    _poly(d, [(250, 780), (790, 240), (950, 400), (410, 940)], c)
    for i in range(1, 11):
        t = i / 11
        x1, y1 = 250 + (790 - 250) * t + 30, 780 - (780 - 240) * t + 30
        d.line([(x1, y1), (x1 + 34, y1 + 34)], fill=INK, width=10)


def _draw_spool(d, c):
    _rrect(d, (350, 260, 850, 340), 20, (230, 234, 240))
    _rrect(d, (350, 860, 850, 940), 20, (230, 234, 240))
    _rrect(d, (400, 340, 800, 860), 14, c)
    for y in range(380, 840, 48):
        d.line([(400, y), (800, y + 24)], fill=tuple(max(0, v - 40) for v in c), width=10)


def _draw_gift(d, c):
    _rrect(d, (260, 500, 940, 960), 24, c)
    _rrect(d, (230, 400, 970, 520), 20, tuple(min(255, v + 30) for v in c))
    d.rectangle((570, 400, 630, 960), fill=(255, 255, 255), outline=INK, width=10)
    d.arc((380, 210, 600, 420), 20, 270, fill=INK, width=24)
    d.arc((600, 210, 820, 420), 270, 520, fill=INK, width=24)


def _draw_box(d, c):
    _poly(d, [(600, 250), (940, 430), (600, 610), (260, 430)], tuple(min(255, v + 50) for v in c))
    _poly(d, [(260, 430), (600, 610), (600, 980), (260, 790)], c)
    _poly(d, [(940, 430), (600, 610), (600, 980), (940, 790)], tuple(max(0, v - 25) for v in c))


DRAWERS = {
    "pen": _draw_pen,
    "pencil": _draw_pencil,
    "notebook": _draw_notebook,
    "folder": _draw_folder,
    "paper": _draw_paper,
    "tape": _draw_tape,
    "scissors": _draw_scissors,
    "bottle": _draw_bottle,
    "razor": _draw_razor,
    "bag": _draw_bag,
    "battery": _draw_battery,
    "ruler": _draw_ruler,
    "spool": _draw_spool,
    "gift": _draw_gift,
    "box": _draw_box,
}


def render_illustration(name, category=""):
    """Returns a Pillow image (800x800). Same item type + category always gives the same picture."""
    icon = pick_icon(name, category)
    idx = sum(ord(ch) for ch in category) % len(ACCENTS)
    img = Image.new("RGB", (SIZE, SIZE), CATEGORY_TINT[idx])
    d = ImageDraw.Draw(img)
    d.ellipse((140, 880, 1060, 1040), fill=tuple(max(0, v - 14) for v in CATEGORY_TINT[idx]))
    DRAWERS[icon](d, ACCENTS[idx])
    return img.resize((800, 800), Image.LANCZOS), icon
