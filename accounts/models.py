"""Tables for the business OWNER's credential changes.

These are deliberately separate from the shopper tables in `catalog` (CredentialChange and
VerificationCode belong to a shopper `Customer`). An owner's history and codes hang off the
Business and its owner login, so nothing an owner does can ever touch a shopper account, and the
reverse. The logic that uses them lives in `accounts/owner_credentials.py`.
"""

from django.db import models

from catalog.models import Business


class OwnerCredentialChange(models.Model):
    """A record that an owner changed their business name, email, contact number or password.

    It lets the owner login say "this email was changed 3 days ago". It keeps the OLD business name
    / email / number as text and, for passwords, only the hash of the OLD password.
    """

    class Kind(models.TextChoices):
        BUSINESS_NAME = "business_name", "Business name"
        EMAIL = "email", "Email"
        PHONE = "phone", "Contact number"
        PASSWORD = "password", "Password"

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="credential_changes")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    old_value = models.CharField(max_length=254, blank=True)  # not used for passwords
    old_password_hash = models.CharField(max_length=128, blank=True)  # passwords only; a hash
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["business", "kind"], name="acc_ownchg_biz_kind")]

    def __str__(self):
        return f"{self.business_id}: {self.kind} changed"


class OwnerVerificationCode(models.Model):
    """A short-lived, single-use code emailed to an owner. Only a keyed hash of it is stored."""

    class Purpose(models.TextChoices):
        CHANGE_EMAIL = "change_email", "Change email (sent to the current email)"
        CHANGE_PHONE = "change_phone", "Change contact number (sent to the email)"
        FORGOT_PASSWORD = "forgot_password", "Forgot password (sent to the email)"

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="verification_codes")
    purpose = models.CharField(max_length=20, choices=Purpose.choices)
    sent_to = models.CharField(max_length=254)
    code_hash = models.CharField(max_length=64)
    attempts = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField()
    verified_at = models.DateTimeField(null=True, blank=True)  # the right code was typed
    used_at = models.DateTimeField(null=True, blank=True)  # consumed: it can never be used again
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["business", "purpose", "created_at"], name="acc_ownvc_biz_purp")]

    def __str__(self):
        return f"{self.business_id}: {self.purpose}"
