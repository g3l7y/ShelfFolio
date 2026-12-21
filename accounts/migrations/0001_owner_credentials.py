import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("catalog", "0017_shopper_settings"),
    ]

    operations = [
        migrations.CreateModel(
            name="OwnerCredentialChange",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("business_name", "Business name"),
                            ("email", "Email"),
                            ("phone", "Contact number"),
                            ("password", "Password"),
                        ],
                        max_length=20,
                    ),
                ),
                ("old_value", models.CharField(blank=True, max_length=254)),
                ("old_password_hash", models.CharField(blank=True, max_length=128)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "business",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="credential_changes",
                        to="catalog.business",
                    ),
                ),
            ],
            options={
                "ordering": ["-created_at", "-pk"],
                "indexes": [models.Index(fields=["business", "kind"], name="acc_ownchg_biz_kind")],
            },
        ),
        migrations.CreateModel(
            name="OwnerVerificationCode",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "purpose",
                    models.CharField(
                        choices=[
                            ("change_email", "Change email (sent to the current email)"),
                            ("change_phone", "Change contact number (sent to the email)"),
                            ("forgot_password", "Forgot password (sent to the email)"),
                        ],
                        max_length=20,
                    ),
                ),
                ("sent_to", models.CharField(max_length=254)),
                ("code_hash", models.CharField(max_length=64)),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("expires_at", models.DateTimeField()),
                ("verified_at", models.DateTimeField(blank=True, null=True)),
                ("used_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "business",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="verification_codes",
                        to="catalog.business",
                    ),
                ),
            ],
            options={
                "ordering": ["-created_at", "-pk"],
                "indexes": [models.Index(fields=["business", "purpose", "created_at"], name="acc_ownvc_biz_purp")],
            },
        ),
    ]
