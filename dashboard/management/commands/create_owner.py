from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from catalog.models import Business
from dashboard.permissions import OWNER_GROUP


class Command(BaseCommand):
    help = (
        "Create or update the owner account from OWNER_USERNAME and OWNER_PASSWORD in .env. "
        "There is no default password: if it is missing or weak, nothing is changed."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset-password",
            action="store_true",
            help="If the owner already exists, set the password from .env",
        )
        parser.add_argument(
            "--rename-from",
            metavar="OLD_USERNAME",
            help="Rename this existing owner to OWNER_USERNAME (and set the .env password)",
        )

    def handle(self, *args, **options):
        username = settings.OWNER_USERNAME.strip()
        password = settings.OWNER_PASSWORD
        if not username or not password:
            raise CommandError("Set OWNER_USERNAME and OWNER_PASSWORD in your .env file first.")

        User = get_user_model()
        group, _ = Group.objects.get_or_create(name=OWNER_GROUP)
        old_name = options["rename_from"]

        if old_name:
            user = User.objects.filter(username=old_name, groups=group).first()
            if user is None:
                raise CommandError(f"There is no owner called '{old_name}'.")
            if old_name != username and User.objects.filter(username=username).exists():
                raise CommandError(f"The username '{username}' is already taken.")
            self.check_password(password, user)
            user.username = username
            user.set_password(password)
            user.save()
            self.stdout.write(self.style.SUCCESS(f"Owner '{old_name}' is now '{username}'."))
            return

        existing = User.objects.filter(username=username).first()
        self.check_password(password, existing or User(username=username))
        if existing:
            if not options["reset_password"]:
                raise CommandError(
                    f"User '{username}' already exists. "
                    "Use --reset-password to change the password."
                )
            existing.set_password(password)
            existing.save()
            existing.groups.add(group)
            self.stdout.write(self.style.SUCCESS(f"Password updated for owner '{username}'."))
            return

        user = User.objects.create_user(username=username, password=password)
        user.groups.add(group)
        original = Business.default()  # the original store, on a brand-new database
        if original.owner_id is None:
            original.owner = user
            original.save(update_fields=["owner"])
        self.stdout.write(self.style.SUCCESS(f"Owner '{username}' created."))

    def check_password(self, password, user):
        try:
            validate_password(password, user=user)
        except ValidationError as exc:
            raise CommandError("Password is too weak: " + " ".join(exc.messages)) from exc
        if len(password) < 12:
            raise CommandError("Password must be at least 12 characters.")
