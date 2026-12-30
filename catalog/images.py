"""Picture handling: check an upload, shrink it to web size, save a thumbnail, record its source.

Every picture ends up as WebP: a main image (max 800 px) and a thumbnail (max 320 px).
"""

import io
import json
import uuid

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.utils import timezone
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import ImageRecord, Product

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
MIN_SIDE = 100
MAX_PIXELS = 40_000_000
MAIN_SIZE = (800, 800)
THUMB_SIZE = (320, 320)
ORIGINAL_SIZE = (2000, 2000)  # the untouched-looking source kept for re-cropping
# Shape of a product card picture (width, height). Keep this equal to the aspect-ratio of
# `.sf-card-media` in static/css/storefront.css; tests/test_crop.py fails if they drift apart.
CARD_RATIO = (1, 1)
MAX_ZOOM = 4.0

Image.MAX_IMAGE_PIXELS = MAX_PIXELS  # Pillow refuses "decompression bombs" beyond this


def open_checked(file):
    """Open an uploaded file as a Pillow image, or raise ValidationError with a plain message."""
    size = getattr(file, "size", None)
    if size is not None and size > MAX_UPLOAD_BYTES:
        raise ValidationError("The picture is too big. The limit is 5 MB.")
    try:
        file.seek(0)
        probe = Image.open(file)
        probe.verify()  # structure check; the file must be reopened afterwards
        file.seek(0)
        img = Image.open(file)
        fmt = img.format
        img.load()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValidationError("This is not a valid picture file.") from exc
    if fmt not in ALLOWED_FORMATS:
        raise ValidationError("Use a JPG, PNG or WebP picture.")
    if min(img.size) < MIN_SIDE:
        raise ValidationError(
            f"The picture is too small. Use at least {MIN_SIDE}x{MIN_SIDE} pixels."
        )
    return img


def to_webp_mode(img):
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        return img.convert("RGBA")
    return img.convert("RGB")


def crop_box(size, ratio=None, x=0.5, y=0.5, zoom=1.0):
    """The part of a picture (width, height) to keep, as (left, top, right, bottom) pixels.

    The box has the card's shape and is the biggest that fits, made smaller by `zoom`.
    x and y say where the box sits in the spare room: 0 = left/top edge, 1 = right/bottom edge,
    0.5 = centered (the automatic crop).
    """
    width, height = size
    rw, rh = ratio or CARD_RATIO
    x, y, zoom = clean_crop(x, y, zoom)
    if width * rh >= height * rw:  # picture is wider than the card: full height, trim the sides
        box_h, box_w = height, height * rw / rh
    else:  # taller than the card: full width, trim top and bottom
        box_w, box_h = width, width * rh / rw
    box_w, box_h = max(1, round(box_w / zoom)), max(1, round(box_h / zoom))
    box_w, box_h = min(box_w, width), min(box_h, height)
    left = round(x * (width - box_w))
    top = round(y * (height - box_h))
    return left, top, left + box_w, top + box_h


def clean_crop(x=0.5, y=0.5, zoom=1.0):
    """Make crop settings safe: numbers only, x and y within 0..1, zoom within 1..MAX_ZOOM."""

    def number(value, default):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return default
        return value if value == value and abs(value) != float("inf") else default

    return (
        min(1.0, max(0.0, number(x, 0.5))),
        min(1.0, max(0.0, number(y, 0.5))),
        min(MAX_ZOOM, max(1.0, number(zoom, 1.0))),
    )


def crop_to_card(img, x=0.5, y=0.5, zoom=1.0, ratio=None):
    return img.crop(crop_box(img.size, ratio, x, y, zoom))


def _webp_bytes(img, size, quality):
    copy = img.copy()
    copy.thumbnail(size, Image.LANCZOS)
    buffer = io.BytesIO()
    copy.save(buffer, "WEBP", quality=quality, method=4)
    return buffer.getvalue()


def make_versions(img, x=0.5, y=0.5, zoom=1.0):
    """Return card-shaped main and thumbnail WebP images; preserve cutout silhouettes."""
    img = to_webp_mode(img)
    # Cutout assets need their full silhouette. Padding with transparency fits wide or tall
    # arrangements into the square card without chopping off products at the edges.
    if (
        img.mode == "RGBA"
        and img.getchannel("A").getextrema()[0] < 255
        and (x, y, zoom) == (0.5, 0.5, 1.0)
    ):
        side = max(img.size)
        img = ImageOps.pad(img, (side, side), color=(0, 0, 0, 0))
    else:
        img = crop_to_card(img, x, y, zoom)
    return _webp_bytes(img, MAIN_SIZE, 82), _webp_bytes(img, THUMB_SIZE, 78)


# --- originals: the uploaded picture is kept (shrunk to 2000 px) so the crop can be changed ----


def original_name(image_name):
    """products/x-1.webp -> products/originals/x-1.webp (same idea for variant pictures)."""
    head, _, tail = image_name.rpartition("/")
    return f"{head}/originals/{tail}"


def _settings_name(image_name):
    return original_name(image_name) + ".json"


def _remove(storage, name):
    if name and storage.exists(name):
        storage.delete(name)


def _original_bytes(img):
    return _webp_bytes(to_webp_mode(img), ORIGINAL_SIZE, 90)


def _store_original(field, data, x, y, zoom):
    """Keep the original (bytes) and the crop settings next to a saved picture (its file field)."""
    storage = field.storage
    _remove(storage, original_name(field.name))
    _remove(storage, _settings_name(field.name))
    storage.save(original_name(field.name), ContentFile(data))
    settings_json = json.dumps({"x": x, "y": y, "zoom": zoom}).encode()
    storage.save(_settings_name(field.name), ContentFile(settings_json))


def _drop_files(field):
    """Delete a saved picture together with its original and crop settings."""
    if field and field.name:
        _remove(field.storage, original_name(field.name))
        _remove(field.storage, _settings_name(field.name))
        field.delete(save=False)


def crop_settings(field):
    """(x, y, zoom) last used for this picture; the automatic crop when unknown."""
    try:
        with field.storage.open(_settings_name(field.name)) as handle:
            data = json.loads(handle.read().decode())
        return clean_crop(data.get("x"), data.get("y"), data.get("zoom"))
    except (OSError, ValueError, AttributeError):
        return clean_crop()


def open_source(field):
    """The picture to crop from: the saved original, or else the picture itself (older pictures)."""
    path = original_name(field.name)
    if not field.storage.exists(path):
        path = field.name
    with field.storage.open(path) as handle:
        img = Image.open(handle)
        img.load()
    return img


def _delete_files(product):
    for field in (product.image, product.thumbnail):
        _drop_files(field)


def set_product_image(product, img, kind, source_url="", license_note="", x=0.5, y=0.5, zoom=1.0):
    """Replace the product's picture (cropped to the card shape), keep a thumbnail and the
    original for re-cropping, and write an ImageRecord (the manifest)."""
    x, y, zoom = clean_crop(x, y, zoom)
    main, thumb = make_versions(img, x, y, zoom)
    token = uuid.uuid4().hex[:8]  # new file name each time, so browsers never show a stale picture
    _delete_files(product)
    product.image.save(f"{product.slug}-{token}.webp", ContentFile(main), save=False)
    product.thumbnail.save(f"{product.slug}-{token}.webp", ContentFile(thumb), save=False)
    if kind != Product.ImageKind.GENERATED:  # drawn illustrations are already card-shaped
        _store_original(product.image, _original_bytes(img), x, y, zoom)
    product.image_kind = kind
    product.save(update_fields=["image", "thumbnail", "image_kind", "updated_at"])
    return ImageRecord.objects.create(
        product=product,
        source_url=source_url,
        license_note=license_note,
        retrieved_at=timezone.now(),
    )


def recrop_product_image(product, x, y, zoom):
    """Cut the product's picture again from its original with new crop settings."""
    x, y, zoom = clean_crop(x, y, zoom)
    source = open_source(product.image)
    main, thumb = make_versions(source, x, y, zoom)
    original = _original_bytes(source)
    token = uuid.uuid4().hex[:8]
    _delete_files(product)
    product.image.save(f"{product.slug}-{token}.webp", ContentFile(main), save=False)
    product.thumbnail.save(f"{product.slug}-{token}.webp", ContentFile(thumb), save=False)
    _store_original(product.image, original, x, y, zoom)
    product.save(update_fields=["image", "thumbnail", "updated_at"])


def clear_product_image(product):
    _delete_files(product)
    product.image = ""
    product.thumbnail = ""
    product.image_kind = Product.ImageKind.PLACEHOLDER
    product.save(update_fields=["image", "thumbnail", "image_kind", "updated_at"])


def set_variant_image(variant, img, x=0.5, y=0.5, zoom=1.0):
    """Give one size its own picture (shown in the shop in place of the product picture),
    cropped to the card shape; the original is kept for re-cropping."""
    x, y, zoom = clean_crop(x, y, zoom)
    main, _thumb = make_versions(img, x, y, zoom)
    token = uuid.uuid4().hex[:8]
    _drop_files(variant.image)
    variant.image.save(f"variant-{variant.pk}-{token}.webp", ContentFile(main), save=False)
    _store_original(variant.image, _original_bytes(img), x, y, zoom)
    variant.save(update_fields=["image", "updated_at"])


def recrop_variant_image(variant, x, y, zoom):
    set_variant_image(variant, open_source(variant.image), x, y, zoom)


def recrop_variant_group(rows, x, y, zoom):
    """Re-crop a variant's picture on all of its pack levels (they share one picture)."""
    source = next((open_source(r.image) for r in rows if r.image), None)
    if source is not None:
        for row in rows:
            set_variant_image(row, source, x, y, zoom)


def clear_variant_image(variant):
    _drop_files(variant.image)
    variant.image = ""
    variant.save(update_fields=["image", "updated_at"])


def write_manifest(path):
    """image_manifest.csv: one line per product picture that is on file (latest record wins)."""
    import csv

    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "product",
                "image_kind",
                "file_path",
                "source_url",
                "license_or_permission",
                "retrieved",
            ]
        )
        for product in Product.objects.exclude(image="").order_by("category__sort_order", "name"):
            record = product.image_records.order_by("-retrieved_at", "-pk").first()
            writer.writerow(
                [
                    product.name,
                    product.image_kind,
                    product.image.name,
                    record.source_url if record else "",
                    record.license_note if record else "",
                    record.retrieved_at.date().isoformat() if record else "",
                ]
            )
