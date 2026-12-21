"""Forgot password on the owner login page. Owner-only: shoppers are never touched."""

import re
from datetime import timedelta

import pytest
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from accounts import owner_credentials as creds
from accounts.models import OwnerVerificationCode
from tests.helpers import make_shopper
from tests.test_shelffolio import make_business

pytestmark = pytest.mark.django_db
PW = "a-long-Passphrase-77"
NEW_PW = "another-Strong-Pass-99"
P = OwnerVerificationCode.Purpose
SENT = "If an account matches, we sent a 6-digit code to its email. It expires in 10 minutes."
URL = "/owner/forgot/"


@pytest.fixture
def owner():
    business = make_business("Mang Tomas Eatery", "tomas@example.com")
    business.email = "tomas@example.com"
    business.contact_number = "0917 111 2222"
    business.save()
    business.owner.set_password(PW)
    business.owner.save()
    return business


def start(client, ident):
    return client.post(URL, {"action": "start", "identifier": ident}, follow=True)


def code_from_mail():
    return re.search(r"\b(\d{6})\b", mail.outbox[-1].subject).group(1)


def verify(client, code):
    return client.post(URL, {"action": "verify", "code": code}, follow=True)


def test_login_page_links_to_forgot_password(client):
    assert reverse("owner:forgot") == URL
    page = client.get(reverse("owner:login")).content.decode()
    assert "Forgot password?" in page and URL in page
    assert client.get(URL).status_code == 200


@pytest.mark.parametrize("ident", ["tomas@example.com", "Mang Tomas Eatery", "mang tomas eatery"])
def test_works_by_email_and_business_name(client, owner, ident):
    assert SENT in start(client, ident).content.decode()
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ["tomas@example.com"]


def test_works_by_username(client, owner):
    owner.owner.username = "tomas_login"
    owner.owner.save()
    start(client, "tomas_login")
    assert len(mail.outbox) == 1


def test_same_text_for_missing_account_and_no_email_sent(client, owner):
    mail.outbox.clear()
    real = start(client, "tomas@example.com").content.decode()
    n = len(mail.outbox)
    fake = start(client, "nobody@example.com").content.decode()
    assert SENT in real and SENT in fake
    assert len(mail.outbox) == n  # nothing new for the unknown account


def test_code_goes_to_the_current_email_only(client, owner):
    creds.change_email(owner, "new@example.com")
    mail.outbox.clear()
    start(client, "Mang Tomas Eatery")
    assert [m.to for m in mail.outbox] == [["new@example.com"]]


def test_wrong_code_gets_five_tries_and_unknown_account_reads_the_same(client, owner):
    start(client, "tomas@example.com")
    real = code_from_mail()
    bad = "000000" if real != "000000" else "111111"
    texts = [verify(client, bad).content.decode() for _ in range(5)]
    assert all("That code is not right, or it has expired." in t for t in texts)
    assert "Choose your new password" not in verify(client, real).content.decode()  # dead after 5 tries
    other = client.__class__()
    start(other, "ghost@example.com")
    assert "That code is not right, or it has expired." in verify(other, "123456").content.decode()


def test_expired_code_is_rejected(client, owner):
    start(client, "tomas@example.com")
    code = code_from_mail()
    OwnerVerificationCode.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
    page = verify(client, code).content.decode()
    assert "not right, or it has expired" in page and "Choose your new password" not in page


def test_password_changes_and_code_is_single_use(client, owner):
    start(client, "tomas@example.com")
    assert "Choose your new password" in verify(client, code_from_mail()).content.decode()
    r = client.post(URL, {"action": "save", "new_password": NEW_PW, "confirm_password": NEW_PW})
    assert r["Location"] == reverse("owner:login")
    assert "_auth_user_id" not in client.session  # not logged in automatically
    owner.owner.refresh_from_db()
    assert owner.owner.check_password(NEW_PW)
    again = client.post(URL, {"action": "save", "new_password": "third-Strong-Pass-55", "confirm_password": "third-Strong-Pass-55"})
    assert again.status_code in (200, 302)
    owner.owner.refresh_from_db()
    assert owner.owner.check_password(NEW_PW)  # second save refused
    assert client.login(username="Mang Tomas Eatery", password=NEW_PW) or client.login(username=owner.owner.username, password=NEW_PW)


def test_old_password_hint_works_after_reset(client, owner):
    start(client, "tomas@example.com")
    verify(client, code_from_mail())
    client.post(URL, {"action": "save", "new_password": NEW_PW, "confirm_password": NEW_PW})
    assert "password was changed" in creds.explain_old_login("Mang Tomas Eatery", PW)


def test_password_step_needs_a_verified_code(client, owner):
    start(client, "tomas@example.com")
    r = client.post(URL, {"action": "save", "new_password": NEW_PW, "confirm_password": NEW_PW}, follow=True)
    assert "enter the verification code first" in r.content.decode()
    owner.owner.refresh_from_db()
    assert owner.owner.check_password(PW)


def test_shoppers_are_untouched_and_shopper_codes_do_not_work(client, owner):
    owner.is_published = True
    owner.save()
    shopper = make_shopper(owner, email="tomas@example.com", username="mang tomas eatery")
    before = shopper.password
    from catalog import credentials as shopper_creds
    from catalog.models import VerificationCode

    shopper_creds.issue_code(shopper, VerificationCode.Purpose.FORGOT_PASSWORD)
    shopper_code = code_from_mail()
    mail.outbox.clear()
    start(client, "tomas@example.com")
    owner_code = code_from_mail()
    if shopper_code != owner_code:
        assert "Choose your new password" not in verify(client, shopper_code).content.decode()
    verify(client, owner_code)
    client.post(URL, {"action": "save", "new_password": NEW_PW, "confirm_password": NEW_PW})
    shopper.refresh_from_db()
    assert shopper.password == before
    assert not shopper.__class__.objects.filter(pk=shopper.pk, password__isnull=True).exists()


def test_start_is_rate_limited(client, owner):
    for _ in range(8):
        assert SENT in start(client, "x@example.com").content.decode()
    assert "Too many tries" in start(client, "x@example.com").content.decode()
