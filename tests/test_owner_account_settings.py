"""The business owner's Account section (Account Details, Account Credentials, Preferences),
the Notifications / Inbox rename, and the wall between owner and shopper accounts."""

import re
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from accounts import owner_credentials as creds
from accounts.models import OwnerCredentialChange, OwnerVerificationCode
from catalog import credentials as shopper_creds
from catalog.models import Business, Customer
from orders.models import ContactMessage, OwnerNotification
from tests.helpers import make_shopper, sf
from tests.test_shelffolio import make_business

pytestmark = pytest.mark.django_db
PW = "a-long-Passphrase-77"
NEW_PW = "another-Strong-Pass-99"
P = OwnerVerificationCode.Purpose


@pytest.fixture
def owner(client):
    """A logged-in owner with a business, an email and a contact number."""
    business = make_business("Mang Tomas Eatery", "tomas@example.com")
    business.contact_number = "0917 111 2222"
    business.email = "tomas@example.com"
    business.save()
    business.owner.set_password(PW)
    business.owner.save()
    client.force_login(business.owner)
    return business


def last_code():
    """The 6-digit code in the newest email."""
    return re.search(r"\b(\d{6})\b", mail.outbox[-1].subject).group(1)


def post(client, action, **data):
    return client.post(reverse("owner:account_credentials"), {"action": action, **data})


def flash(client, response=None):
    """Messages of the next credentials page, as plain text (they show inside the pop-up)."""
    page = client.get(reverse("owner:account_credentials") + "?open=email").content.decode()
    return page


# ----------------------------------------------------------------------------- menu and old pages


def test_menu_has_account_notifications_inbox_and_no_old_items(client, owner):
    page = client.get(reverse("owner:dashboard")).content.decode()
    assert ">Notifications" in page and "Inbox" in page and ">Settings<" in page.replace("</span>", "<") and ">Account<" not in page.replace("</span>", "<")
    for gone in ("Order Settings", "Prices &amp; selling", "Shopper Messages", "Change password", "Social &amp; contact links"):
        assert gone not in page


def test_old_urls_forward_to_their_new_home(client, owner):
    assert client.get("/owner/order-settings/")["Location"] == reverse("owner:account_preferences")
    assert client.get("/owner/shop-options/")["Location"] == reverse("owner:account_preferences")
    assert client.get("/owner/messages/")["Location"] == reverse("owner:messages")
    assert reverse("owner:messages") == "/owner/inbox/"


# ----------------------------------------------------------------------------- Account Details


def test_details_shows_business_name_read_only(client, owner):
    page = client.get(reverse("owner:account_details")).content.decode()
    assert 'aria-readonly="true"' in page and "Mang Tomas Eatery" in page
    assert 'name="business_name"' not in page and 'name="name"' not in page
    for gone in ("First Name", "Last Name", "Username"):
        assert gone not in page


def test_details_cannot_change_the_name_email_or_number(client, owner):
    client.post(reverse("owner:account_details"), {
        "name": "Hacked", "business_name": "Hacked", "email": "x@example.com", "contact_number": "09990000000",
        "facebook_page": "@tomaseatery",
    })
    owner.refresh_from_db()
    assert owner.name == "Mang Tomas Eatery" and owner.email == "tomas@example.com"
    assert owner.contact_number == "0917 111 2222" and owner.facebook_page == "tomaseatery"


# ----------------------------------------------------------------------------- Preferences


def test_preferences_has_every_old_setting_and_saves_both_groups(client, owner):
    page = client.get(reverse("owner:account_preferences")).content.decode()
    for text in ("Prices and Selling", "Pickup and Delivery", "Orders From Outside Your Area",
                 "Where You Get Told About New Orders", "Send a test email", "<details"):
        assert text in page
    r = client.post(reverse("owner:account_preferences"), {
        "show_pack_price": "on", "sell_pack": "on", "allow_pickup": "on", "allow_delivery": "on",
        "local_areas": "Dasmariñas City", "local_fee": "0", "local_estimate": "x", "outside_estimate": "y",
        "pickup_estimate": "z", "pickup_address": "12 Rizal St", "pickup_hours": "9 to 6",
    })
    assert r.status_code == 302
    owner.refresh_from_db()
    assert (owner.show_pack_price, owner.show_retail_price, owner.sell_pack, owner.sell_retail) == (True, False, True, False)


def test_preferences_saves_nothing_when_one_group_is_invalid(client, owner):
    r = client.post(reverse("owner:account_preferences"), {"show_pack_price": "on", "allow_pickup": "on"})  # no address/hours
    assert r.status_code == 200
    owner.refresh_from_db()
    assert owner.sell_pack is True  # the Prices & selling group was not saved either


# ----------------------------------------------------------------------------- business name (the username)


def test_changing_business_name_needs_the_current_password_first(client, owner):
    r = post(client, "name_save", new_name="Tomas Grill")
    assert r.status_code == 302
    owner.refresh_from_db()
    assert owner.name == "Mang Tomas Eatery"  # refused: not unlocked
    post(client, "name_unlock", current_password="wrong-password")
    post(client, "name_save", new_name="Tomas Grill")
    owner.refresh_from_db()
    assert owner.name == "Mang Tomas Eatery"
    post(client, "name_unlock", current_password=PW)
    r = post(client, "name_save", new_name="Tomas Grill")
    assert "done=1" in r["Location"]
    owner.refresh_from_db()
    assert owner.name == "Tomas Grill" and owner.slug  # the storefront link is not touched
    assert owner.credential_changes.get(kind="business_name").old_value == "Mang Tomas Eatery"
    assert "business name was changed" in mail.outbox[-1].subject.lower()


def test_business_name_must_be_unique(client, owner):
    make_business("Taken Name", "t@example.com")
    post(client, "name_unlock", current_password=PW)
    r = post(client, "name_save", new_name="taken name")
    assert r.status_code == 200 and "already taken" in r.content.decode()
    owner.refresh_from_db()
    assert owner.name == "Mang Tomas Eatery"


def test_wrong_current_password_is_limited(client, owner):
    for _ in range(5):
        post(client, "name_unlock", current_password="nope")
    post(client, "name_unlock", current_password=PW)  # even the right one waits now
    assert creds.check_current_password(owner, PW).ok is False


def test_login_by_new_name_works_and_old_name_gives_a_hint(client, owner):
    post(client, "name_unlock", current_password=PW)
    post(client, "name_save", new_name="Tomas Grill")
    client.logout()
    login = reverse("owner:login")
    assert client.post(login, {"username": "tomas grill", "password": PW}).status_code == 302
    client.logout()
    page = client.post(login, {"username": "Mang Tomas Eatery", "password": PW}).content.decode()
    assert "business name was changed today" in page and "Tomas Grill" not in page  # never reveals the new one
    # a wrong password learns nothing: the same words as for a name that never existed
    wrong = client.post(login, {"username": "Mang Tomas Eatery", "password": "wrong-pass"}).content.decode()
    nobody = client.post(login, {"username": "No Such Shop", "password": "wrong-pass"}).content.decode()
    assert "do not match" in wrong and "do not match" in nobody and "changed" not in wrong
    assert "changed" not in client.post(login, {"username": "No Such Shop", "password": PW}).content.decode()


def test_old_name_of_a_legacy_login_stops_working(client):
    from django.contrib.auth.models import Group

    user = get_user_model().objects.create_user("Old Shop", password=PW)
    user.groups.add(Group.objects.get_or_create(name="Owner")[0])
    business = Business.objects.create(owner=user, name="Old Shop", slug="old-shop", email="o@example.com")
    creds.change_business_name(business, "New Shop")
    user.refresh_from_db()
    assert user.username == "New Shop"
    page = client.post(reverse("owner:login"), {"username": "Old Shop", "password": PW}).content.decode()
    assert "business name was changed" in page


# ----------------------------------------------------------------------------- email


def test_email_change_flow_codes_and_messages(client, owner):
    post(client, "email_send")
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ["tomas@example.com"]  # to the CURRENT email
    code = last_code()
    row = OwnerVerificationCode.objects.get()
    assert code not in row.code_hash and len(row.code_hash) == 64  # only a keyed hash is stored
    # nothing changes before the code is right
    post(client, "email_save", new_email="new@example.com")
    owner.refresh_from_db()
    assert owner.email == "tomas@example.com"
    post(client, "email_verify", code="000000" if code != "000000" else "111111")
    assert creds.verified_code(owner, P.CHANGE_EMAIL) is None
    post(client, "email_verify", code=code)
    r = post(client, "email_save", new_email="New@Example.com")
    assert "done=1" in r["Location"]
    owner.refresh_from_db()
    owner.owner.refresh_from_db()
    assert owner.email == "new@example.com" and owner.owner.email == "new@example.com"
    assert owner.owner.username == "new@example.com"  # the old email stops working as a login
    recipients = [m.to[0] for m in mail.outbox[1:]]
    assert "new@example.com" in recipients and "tomas@example.com" in recipients  # new one told, old one warned
    assert "now your email" in next(m for m in mail.outbox if m.to == ["new@example.com"]).subject.lower()
    assert owner.credential_changes.get(kind="email").old_value == "tomas@example.com"
    # single use: the same code cannot be used again
    assert creds.verified_code(owner, P.CHANGE_EMAIL) is None
    assert post(client, "email_save", new_email="third@example.com").status_code == 302
    owner.refresh_from_db()
    assert owner.email == "new@example.com"


def test_old_email_login_gets_a_hint_and_new_email_logs_in(client, owner):
    creds.change_email(owner, "new@example.com")
    client.logout()
    login = reverse("owner:login")
    assert client.post(login, {"username": "new@example.com", "password": PW}).status_code == 302
    client.logout()
    page = client.post(login, {"username": "tomas@example.com", "password": PW}).content.decode()
    assert "email was changed today" in page and "new@example.com" not in page
    assert "email was changed" not in client.post(login, {"username": "tomas@example.com", "password": "nope-nope"}).content.decode()


def test_email_cannot_be_one_that_is_in_use(client, owner):
    make_business("Other", "other@example.com")
    post(client, "email_send")
    post(client, "email_verify", code=last_code())
    r = post(client, "email_save", new_email="Other@example.com")
    assert r.status_code == 200 and "already uses" in r.content.decode()
    owner.refresh_from_db()
    assert owner.email == "tomas@example.com"


def test_codes_expire_die_after_five_wrong_tries_and_are_rate_limited(client, owner):
    post(client, "email_send")
    code = last_code()
    OwnerVerificationCode.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert creds.check_code(owner, P.CHANGE_EMAIL, code).ok is False  # expired
    OwnerVerificationCode.objects.all().delete()
    # rate limit: one per minute, three per 15 minutes
    assert creds.issue_code(owner, P.CHANGE_EMAIL).ok
    assert creds.issue_code(owner, P.CHANGE_EMAIL).ok is False
    OwnerVerificationCode.objects.update(created_at=timezone.now() - timedelta(minutes=2))
    assert creds.issue_code(owner, P.CHANGE_EMAIL).ok
    OwnerVerificationCode.objects.update(created_at=timezone.now() - timedelta(minutes=2))
    assert creds.issue_code(owner, P.CHANGE_EMAIL).ok
    OwnerVerificationCode.objects.update(created_at=timezone.now() - timedelta(minutes=2))
    assert "Too many codes" in creds.issue_code(owner, P.CHANGE_EMAIL).message
    # five wrong tries kill the newest code
    live = creds.live_code(owner, P.CHANGE_EMAIL)
    assert live is not None
    for _ in range(5):
        creds.check_code(owner, P.CHANGE_EMAIL, "123456" if last_code() != "123456" else "654321")
    assert creds.live_code(owner, P.CHANGE_EMAIL) is None


# ----------------------------------------------------------------------------- contact number


def test_phone_change_emails_the_code_then_tells_the_new_number_by_email_when_sms_is_off(client, owner):
    post(client, "phone_send")
    assert mail.outbox[0].to == ["tomas@example.com"]
    post(client, "phone_verify", code=last_code())
    r = post(client, "phone_save", new_phone="0918 333 4444")
    assert "done=1" in r["Location"]
    owner.refresh_from_db()
    assert owner.contact_number == "0918 333 4444"
    assert owner.credential_changes.get(kind="phone").old_value == "0917 111 2222"
    assert "contact number was changed" in mail.outbox[-1].subject.lower()  # SMS is not connected: told by email


def test_phone_change_texts_the_new_number_when_sms_works(client, owner, monkeypatch):
    from orders import channels

    sent = []

    class Fake:
        def send(self, to, subject, body, **kw):
            sent.append((to, body))

    monkeypatch.setattr(channels, "provider_for", lambda name: Fake())
    assert creds.change_phone(owner, "0918 333 4444") == "sms"
    assert sent and sent[0][0] == "0918 333 4444"


def test_phone_must_be_valid_and_new(client, owner):
    post(client, "phone_send")
    post(client, "phone_verify", code=last_code())
    assert "valid contact number" in post(client, "phone_save", new_phone="abc").content.decode()
    assert "already your contact number" in post(client, "phone_save", new_phone="0917 111 2222").content.decode()


# ----------------------------------------------------------------------------- password


def test_password_change_needs_current_password_and_keeps_you_logged_in(client, owner):
    assert post(client, "password_save", new_password=NEW_PW, confirm_password=NEW_PW).status_code == 302
    owner.owner.refresh_from_db()
    assert owner.owner.check_password(PW)  # refused: not unlocked
    post(client, "password_unlock", current_password=PW)
    r = post(client, "password_save", new_password="123", confirm_password="123")
    assert r.status_code == 200  # too weak
    r = post(client, "password_save", new_password=NEW_PW, confirm_password=NEW_PW)
    assert "done=1" in r["Location"]
    owner.owner.refresh_from_db()
    assert owner.owner.check_password(NEW_PW)
    assert client.get(reverse("owner:dashboard")).status_code == 200  # still logged in
    assert creds.explain_old_login("Mang Tomas Eatery", PW).startswith("Your password was changed today")
    client.logout()
    page = client.post(reverse("owner:login"), {"username": "tomas@example.com", "password": PW}).content.decode()
    assert "Your password was changed today" in page
    assert client.post(reverse("owner:login"), {"username": "tomas@example.com", "password": NEW_PW}).status_code == 302


def test_forgot_password_emails_a_code(client, owner):
    post(client, "forgot_send")
    assert mail.outbox[0].to == ["tomas@example.com"]
    post(client, "forgot_save", new_password=NEW_PW, confirm_password=NEW_PW)  # no code yet: refused
    owner.owner.refresh_from_db()
    assert owner.owner.check_password(PW)
    post(client, "forgot_verify", code=last_code())
    r = post(client, "forgot_save", new_password=NEW_PW, confirm_password=NEW_PW)
    assert "done=1" in r["Location"]
    owner.owner.refresh_from_db()
    assert owner.owner.check_password(NEW_PW)
    assert creds.verified_code(owner, P.FORGOT_PASSWORD) is None  # used up


def test_credentials_page_shows_current_values_and_history(client, owner):
    creds.change_phone(owner, "0918 333 4444")
    page = client.get(reverse("owner:account_credentials")).content.decode()
    for text in ("Mang Tomas Eatery", "tomas@example.com", "0918 333 4444", "Contact number changed", "modal-name",
                 "modal-email", "modal-phone", "modal-password", "Forgot password"):
        assert text in page


# ----------------------------------------------------------------------------- owner and shopper stay separate


def test_owner_changes_never_touch_a_shopper_and_the_reverse(client, owner):
    owner.is_published = True
    owner.save()
    shopper = make_shopper(owner, "tomas@example.com", username="tomas", phone="0917 111 2222", full_name="Same Details")
    other_shop = make_business("Elsewhere", "else@example.com")
    stranger = make_shopper(other_shop, "tomas@example.com", username="tomas")
    shopper_pw = shopper.password
    # owner changes name, email, number and password
    creds.change_business_name(owner, "Tomas Grill")
    creds.change_email(owner, "new@example.com")
    creds.change_phone(owner, "0918 333 4444")
    creds.change_password(owner, NEW_PW)
    for c in (shopper, stranger):
        c.refresh_from_db()
    assert (shopper.email, shopper.username, shopper.phone, shopper.password) == ("tomas@example.com", "tomas", "0917 111 2222", shopper_pw)
    assert stranger.email == "tomas@example.com"
    assert not shopper.credential_changes.exists() and not shopper.verification_codes.exists()
    # a shopper changes everything
    owner.refresh_from_db()
    owner.owner.refresh_from_db()
    before = (owner.name, owner.email, owner.contact_number, owner.owner.password, owner.owner.username)
    shopper_creds.change_username(shopper, "newtomas")
    shopper_creds.change_email(shopper, "shopper-new@example.com")
    shopper_creds.change_phone(shopper, "0999 000 1111")
    shopper_creds.change_password(shopper, "Sh0pper-new-pass-55")
    owner.refresh_from_db()
    owner.owner.refresh_from_db()
    assert before == (owner.name, owner.email, owner.contact_number, owner.owner.password, owner.owner.username)
    assert owner.credential_changes.count() == 4  # only the owner's own four changes
    assert Customer.objects.filter(business=owner).count() == 1


def test_shopper_codes_and_owner_codes_cannot_be_swapped(client, owner):
    shopper = make_shopper(owner, "shop@example.com", username="shopper1")
    shopper_creds.issue_code(shopper, shopper_creds.P.CHANGE_EMAIL)
    shopper_code = last_code()
    assert creds.check_code(owner, P.CHANGE_EMAIL, shopper_code).ok is False  # a shopper's code is worthless here
    creds.issue_code(owner, P.CHANGE_EMAIL)
    assert shopper_creds.check_code(shopper, shopper_creds.P.CHANGE_EMAIL, last_code()).ok is False


def test_a_shopper_cannot_open_the_owner_account_pages(client, owner):
    shopper = make_shopper(owner, "shop@example.com", username="shopper1")
    owner_client = client
    owner_client.logout()
    from tests.helpers import PW as SHOPPER_PW
    owner_client.post(sf("customer_login") if False else reverse("storefront:customer_login", args=[owner.slug]),
                      {"username": "shopper1", "password": SHOPPER_PW})
    for name in ("account_details", "account_credentials", "account_preferences", "notifications"):
        r = owner_client.get(reverse(f"owner:{name}"))
        assert r.status_code in (302, 403) and (r.status_code == 403 or "login" in r["Location"])
    assert shopper.pk


# ----------------------------------------------------------------------------- Notifications and Inbox


def test_notifications_page_starts_empty_with_a_clean_empty_state(client, owner):
    assert not OwnerNotification.objects.exists()  # nothing is ever seeded
    page = client.get(reverse("owner:notifications")).content.decode()
    assert "No notifications yet" in page and "Mark All Read" not in page
    assert client.get("/owner/notifications/").status_code == 200


def test_notifications_show_only_real_events_and_can_be_marked_read(client, owner):
    msg_url = reverse("storefront:contact", args=[owner.slug])
    Business.objects.filter(pk=owner.pk).update(is_published=True)  # shoppers only reach a published store
    client.logout()
    client.post(msg_url, {"name": "Ben", "phone": "09171234567", "message": "How much?"})
    client.force_login(owner.owner)
    notes = OwnerNotification.objects.filter(business=owner)
    assert notes.count() == 1 and "New message" in notes.get().title
    page = client.get(reverse("owner:notifications")).content.decode()
    assert "New message" in page and "Ben" in page and "Mark All Read" in page
    assert client.get(reverse("owner:dashboard")).context["owner_notifications_unread"] == 1
    client.post(reverse("owner:notifications_read"))
    assert not notes.filter(is_read=False).exists()


def test_notifications_are_private_to_their_business(client, owner):
    other = make_business("Elsewhere", "else@example.com")
    OwnerNotification.objects.create(business=other, title="Not yours", body="secret")
    assert "Not yours" not in client.get(reverse("owner:notifications")).content.decode()


def test_inbox_is_the_shopper_messages_page(client, owner):
    ContactMessage.objects.create(business=owner, name="Ben", phone="0917", message="Hello there")
    page = client.get(reverse("owner:messages")).content.decode()
    assert "<h1 class=\"h4 mb-3\">Inbox</h1>" in page and "Hello there" in page
    assert "Shopper Messages" not in page
