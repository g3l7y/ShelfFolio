"""Shopper accounts become their own thing, scoped to one store.

Before: a Customer was a row linked to a Django user, so a shopper's login lived in the same table
as the owners' logins. After: a Customer has its own email and password and belongs to one business.

Existing shoppers stay at the store they signed up at (the Emel James Store for all current ones),
keep their wishlist and notifications, and keep their password (the hash is copied, so they do not
need to reset it). The old shopper-only Django users are then removed, so nothing a shopper owns can
log in to ShelfFolio. A user who is also an owner/staff/superuser is kept (only the link is cut) and
their password is NOT copied into the shopper account.
"""

import django.db.models.deletion
from django.db import migrations, models


def _privileged(user):
    return user.is_staff or user.is_superuser or user.groups.filter(name="Owner").exists()


def copy_from_users(apps, schema_editor):
    Customer = apps.get_model("catalog", "Customer")
    for customer in Customer.objects.select_related("user"):
        user = customer.user
        customer.email = (user.email or user.username).strip().lower()
        customer.password = "!" if _privileged(user) or user.password.startswith("!") else user.password
        customer.is_active = user.is_active
        customer.last_login = user.last_login
        customer.save()


def delete_shopper_users(apps, schema_editor):
    Customer = apps.get_model("catalog", "Customer")
    User = apps.get_model("auth", "User")
    ids = [c.user_id for c in Customer.objects.select_related("user") if c.user_id and not _privileged(c.user)]
    User.objects.filter(pk__in=ids).delete()  # customers are kept: their link is SET_NULL


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0012_wishlist_notifications"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("account", "__latest__"),
        ("socialaccount", "__latest__"),
    ]

    operations = [
        migrations.AddField("customer", "email", models.EmailField(max_length=254, null=True)),
        migrations.AddField("customer", "password", models.CharField(max_length=128, default="!")),
        migrations.AddField("customer", "is_active", models.BooleanField(default=True)),
        migrations.AddField("customer", "last_login", models.DateTimeField(blank=True, null=True)),
        migrations.RunPython(copy_from_users, migrations.RunPython.noop),
        migrations.AlterField(
            "customer",
            "user",
            models.OneToOneField(
                null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to="auth.user"
            ),
        ),
        migrations.RunPython(delete_shopper_users, migrations.RunPython.noop),
        migrations.RemoveField("customer", "user"),
        migrations.AlterField("customer", "email", models.EmailField(max_length=254)),
        migrations.AddConstraint(
            "customer",
            models.UniqueConstraint(fields=("business", "email"), name="unique_customer_email_per_business"),
        ),
    ]
