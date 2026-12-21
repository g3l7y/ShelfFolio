"""Bulk photo import: real photos replace illustrations, and --revert brings them back."""

import io

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from PIL import Image

from catalog.models import Category, Product

pytestmark = pytest.mark.django_db


def make_product():
    cat = Category.objects.create(name="PENS", slug="pens")
    return Product.objects.create(name="HBW BALLPEN", slug="hbw-ballpen", category=cat, brand="HBW")


def photo(path, size=(300, 300)):
    Image.new("RGB", size, (200, 30, 30)).save(path, "JPEG")


def test_import_attaches_photo_and_records_source(tmp_path):
    p = make_product()
    photo(tmp_path / "hbw-ballpen.jpg")
    call_command("import_photos", str(tmp_path), "--license", "Owner permission")
    p.refresh_from_db()
    assert p.image and p.image_kind == Product.ImageKind.BRAND_SOURCED
    assert "Owner permission" in p.image_records.get().license_note


def test_import_needs_a_license_and_skips_unknown_files(tmp_path, capsys):
    make_product()
    photo(tmp_path / "nothing.jpg")
    with pytest.raises(CommandError):
        call_command("import_photos", str(tmp_path))
    call_command("import_photos", str(tmp_path), "--license", "x")
    assert "no product" in capsys.readouterr().out


def test_dry_run_changes_nothing(tmp_path):
    p = make_product()
    photo(tmp_path / "hbw-ballpen.jpg")
    call_command("import_photos", str(tmp_path), "--license", "x", "--dry-run")
    p.refresh_from_db()
    assert not p.image


def test_too_small_photo_is_skipped(tmp_path):
    p = make_product()
    photo(tmp_path / "hbw-ballpen.jpg", size=(40, 40))
    call_command("import_photos", str(tmp_path), "--license", "x")
    p.refresh_from_db()
    assert not p.image


def test_revert_restores_illustration(tmp_path):
    p = make_product()
    photo(tmp_path / "hbw-ballpen.jpg")
    call_command("import_photos", str(tmp_path), "--license", "x")
    call_command("import_photos", "--revert")
    p.refresh_from_db()
    assert p.image_kind == Product.ImageKind.GENERATED and p.image


def test_worklist_lists_products_without_real_photos(tmp_path, settings):
    settings.BASE_DIR = tmp_path
    make_product()
    out = io.StringIO()
    call_command("photo_worklist", stdout=out)
    text = (tmp_path / "reports" / "photo_worklist.csv").read_text(encoding="utf-8-sig")
    assert "hbw-ballpen.jpg" in text and "HBW HBW BALLPEN" in text or "HBW BALLPEN" in text
