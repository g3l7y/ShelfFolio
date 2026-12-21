"""Copy the shop from this computer (db.sqlite3 and media/) to the hosted database and storage.

    python manage.py copy_to_cloud

It backs up db.sqlite3 first, copies every table, compares the record counts and uploads the
pictures. The local files are kept. Running it again only uploads pictures that are missing; it
will not overwrite a hosted database that already has a shop in it unless you add --replace.
"""

import io
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from datetime import datetime
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files import File
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from catalog.models import Product, Variant


def backup_sqlite(path):
    """A consistent copy of the database file, even while the site is running."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = path.with_name(f"{path.name}.backup-before-cloud-{stamp}")
    with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(target)) as copy:
        source.backup(copy)
    return target


def counts(alias):
    return {
        model._meta.label: model._base_manager.using(alias).count()
        for model in apps.get_models(include_auto_created=True)
        if model._meta.managed and not model._meta.proxy
    }


class Command(BaseCommand):
    help = "Copy the local database and pictures to the hosted database and storage."

    def add_arguments(self, parser):
        parser.add_argument(
            "--replace",
            action="store_true",
            help="Erase the hosted database and copy this computer's data over it.",
        )

    def handle(self, *args, replace=False, **options):
        if "local" not in settings.DATABASES:
            raise CommandError("Put DATABASE_URL in .env first (see docs/hosted-data.md).")
        source = Path(settings.DATABASES["local"]["NAME"])
        if not source.exists():
            raise CommandError(f"There is no local database at {source}.")
        self.stdout.write(f"Backup: {backup_sqlite(source).name}")
        self.copy_database(replace)
        self.copy_pictures()

    def copy_database(self, replace):
        call_command("migrate", database="local", verbosity=0)
        self.stdout.write("Preparing the hosted database...")
        call_command("migrate", database="default", verbosity=0)
        has_shop = Product.objects.exists() or get_user_model().objects.exists()
        if has_shop and not replace:
            self.stdout.write(
                "The hosted database already has a shop in it, so no records were copied. "
                "To erase it and copy this computer's data again, add --replace."
            )
            return

        buffer = io.StringIO()
        call_command("dumpdata", database="local", use_base_manager=True, stdout=buffer)
        with tempfile.TemporaryDirectory() as folder:  # holds password hashes: removed at once
            fixture = Path(folder) / "shop.json"
            fixture.write_text(buffer.getvalue(), encoding="utf-8")
            self.stdout.write("Copying records...")
            with transaction.atomic():  # any problem leaves the hosted database as it was
                call_command(
                    "flush", database="default", interactive=False,
                    inhibit_post_migrate=True, verbosity=0,
                )
                call_command("loaddata", str(fixture), database="default", verbosity=0)
                self.check_counts()

    def check_counts(self):
        local, hosted = counts("local"), counts("default")
        self.stdout.write(f"{'Table':34}{'local':>8}{'hosted':>8}")
        for label in sorted(local):
            if local[label] or hosted[label]:
                self.stdout.write(f"{label:34}{local[label]:>8}{hosted[label]:>8}")
        different = [label for label in local if local[label] != hosted[label]]
        if different:
            raise CommandError("Record counts differ: " + ", ".join(different))
        self.stdout.write(self.style.SUCCESS("All record counts match."))

    def copy_pictures(self):
        if not settings.S3_BUCKET:
            self.stdout.write("S3_BUCKET is not set, so the pictures were not uploaded.")
            return
        root = Path(settings.MEDIA_ROOT)
        files = {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.is_file()}

        def upload(name):
            path = files[name]
            if default_storage.exists(name) and default_storage.size(name) == path.stat().st_size:
                return False
            with path.open("rb") as handle:
                default_storage.save(name, File(handle))
            return True

        self.stdout.write(f"Uploading {len(files)} picture files...")
        sent, failed = 0, []
        with ThreadPoolExecutor(max_workers=8) as pool:
            jobs = {pool.submit(upload, name): name for name in files}
            for done, job in enumerate(as_completed(jobs), start=1):
                try:
                    sent += job.result()
                except Exception as exc:  # noqa: BLE001 - report every file, keep going
                    failed.append(f"{jobs[job]}: {exc}")
                if done % 250 == 0:
                    self.stdout.write(f"  {done} of {len(files)}")
        if failed:
            raise CommandError(
                f"{len(failed)} files did not upload (run the command again). First: {failed[0]}"
            )
        self.stdout.write(f"{sent} uploaded, {len(files) - sent} already there.")

        used = set()
        for model, fields in ((Product, ("image", "thumbnail")), (Variant, ("image",))):
            for row in model.objects.values_list(*fields):
                used.update(name for name in row if name)
        missing = sorted(n for n in used - set(files) if not default_storage.exists(n))
        if missing:
            self.stdout.write(
                f"Warning: {len(missing)} pictures named in the database could not be found, "
                f"for example {missing[0]}."
            )
        self.stdout.write(self.style.SUCCESS("Pictures are in the hosted storage."))
