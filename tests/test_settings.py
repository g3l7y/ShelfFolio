"""Shopper Settings: the three tabs, credential changes with proof (password / codes), the
change history and the helpful old-login messages, forgot password, and notification preferences."""

import re
from datetime import timedelta

import pytest
import requests
from django.core import mail
from django.core.cache import cache
from django.contrib.auth import get_user_model
from django.utils import timezone
from helpers import PW, make_shopper, sf

from catalog import credentials, news
from catalog.models import Business, CredentialChange, Customer, VerificationCode
from orders import notify
from orders.models import Order, OutboundMessage

pytestmark = pytest.mark.django_db
NEW_PW = "Brand-new-pass-77"


@pytest.fixture
def store():
    return Business.default()


@pytest.fixture
def texts(settings, monkeypatch):
    """Texting connected for real (Semaphore) but the HTTP call is captured, never made."""
    settings.SMS_PROVIDER, settings.SEMAPHORE_API_KEY = "semaphore", "test-key"
    sent = []

    class Resp:
        status_code = 200
        text = ""

        def json(self):
            return [{"status": "Pending"}]

    def post(url, data=None, **kw):
        sent.append(data)
        return Resp()

    monkeypatch.setattr(requests, "post", post)
    return sent


@pytest.fixture
def mia(store, client):
    c = make_shopper(store, "mia@example.com", username="mia", phone="0917 123 4567")
    assert client.post(sf("customer_login"), {"username": "mia", "password": PW}).status_code == 302
    return c


def code_from(text):
    return re.search(r"\b(\d{6})\b", text).group(1)


def last_email_code():
    return code_from(mail.outbox[-1].body)


def act(client, action, **data):
    return client.post(sf("customer_credentials"), {"action": action, **data}, follow=True)


# ---------------------------------------------------------------- menu and tabs


def test_profile_menu_shows_only_settings_and_log_out_when_logged_in(client, mia):
    html = client.get(sf("home")).content.decode()
    menu = html[html.index("sf-dropdown-narrow"):]
    menu = menu[:menu.index("Log Out</button>") + 20]
    assert ">Settings</a>" in menu and "Log Out" in menu
    for gone in ("My Account", "My Orders", "My Wishlist"):
        assert gone not in menu
    assert "Log In" not in menu


def test_profile_menu_logged_out_is_unchanged(client, store):
    html = client.get(sf("home")).content.decode()
    menu = html[html.index("sf-dropdown-narrow"):]
    assert "Log In" in menu and "Sign Up" in menu and "Settings" not in menu[:menu.index("</div>")]


def test_three_tabs_on_every_settings_page(client, mia):
    for name in ("customer_account", "customer_credentials", "customer_preferences"):
        r = client.get(sf(name))
        html = r.content.decode()
        assert r.status_code == 200
        for tab in ("Account Details", "Account Credentials", "Preferences", "Keep Shopping", "Log Out"):
            assert tab in html


def test_settings_pages_need_login(client, store):
    for name in ("customer_account", "customer_credentials", "customer_preferences"):
        assert client.get(sf(name)).status_code == 302


def test_account_details_shows_username_and_phone_read_only(client, mia):
    html = client.get(sf("customer_account")).content.decode()
    # plain display boxes: not form controls, so no click, focus, tab stop or typing cursor
    assert 'id="ro-username"' in html and 'id="ro-phone"' in html
    assert not re.search(r'<input[^>]*(ro-username|ro-phone)', html)
    assert 'name="username"' not in html and 'name="phone"' not in html
    note, first = html.index("are changed under"), html.index('name="first_name"')
    assert note < first  # the note sits above the First Name row


# ---------------------------------------------------------------- username (current password first)


def test_username_needs_current_password_first(client, mia):
    # cannot skip the password step
    r = act(client, "username_save", new_username="mia2")
    assert Customer.objects.get(pk=mia.pk).username == "mia"
    assert 'name="new_username"' not in client.get(sf("customer_credentials")).content.decode()
    # wrong password does not unlock
    act(client, "username_unlock", current_password="wrong")
    assert 'name="new_username"' not in client.get(sf("customer_credentials")).content.decode()
    # right password unlocks the new username box
    act(client, "username_unlock", current_password=PW)
    assert 'name="new_username"' in client.get(sf("customer_credentials")).content.decode()
    r = act(client, "username_save", new_username="Mia.New")
    assert Customer.objects.get(pk=mia.pk).username == "mia.new"
    assert CredentialChange.objects.get(kind="username").old_value == "mia"
    assert any("username was changed" in m.subject.lower() for m in mail.outbox)
    # unlock is used up
    act(client, "username_save", new_username="again")
    assert Customer.objects.get(pk=mia.pk).username == "mia.new"


def test_username_rules_and_clash(client, store, mia):
    make_shopper(store, "bob@example.com", username="bob")
    act(client, "username_unlock", current_password=PW)
    r = act(client, "username_save", new_username="BOB")
    assert "taken" in r.content.decode() and Customer.objects.get(pk=mia.pk).username == "mia"
    r = act(client, "username_save", new_username="no spaces")
    assert Customer.objects.get(pk=mia.pk).username == "mia"


def test_wrong_current_password_is_limited(client, mia):
    for _ in range(credentials.PASSWORD_TRIES):
        act(client, "username_unlock", current_password="bad")
    r = act(client, "username_unlock", current_password=PW)  # even the right one waits now
    assert "Too many wrong passwords" in r.content.decode()


# ---------------------------------------------------------------- email (code to the contact number)


def start_email_change(client, texts=None):
    mail.outbox.clear()
    act(client, "email_send")
    assert mail.outbox[-1].to == ["mia@example.com"]  # emailed to the CURRENT email
    return last_email_code()


def test_email_change_full_flow(client, mia, texts):
    code = start_email_change(client)
    assert not texts  # no text message is sent for this code
    page = client.get(sf("customer_credentials")).content.decode()
    assert 'name="new_email"' not in page and "your current email" in page
    act(client, "email_save", new_email="new@example.com")
    assert Customer.objects.get(pk=mia.pk).email == "mia@example.com"
    act(client, "email_verify", code=code)
    assert 'name="new_email"' in client.get(sf("customer_credentials")).content.decode()
    mail.outbox.clear()
    act(client, "email_save", new_email="New@Example.com")
    assert Customer.objects.get(pk=mia.pk).email == "new@example.com"
    to_new = [m for m in mail.outbox if m.to == ["new@example.com"]]
    assert to_new and "now your email address" in to_new[0].subject
    assert any(m.to == ["mia@example.com"] for m in mail.outbox)
    act(client, "email_save", new_email="third@example.com")
    assert Customer.objects.get(pk=mia.pk).email == "new@example.com"


def test_email_change_rejects_taken_or_same_email(client, store, mia):
    make_shopper(store, "bob@example.com", username="bob")
    act(client, "email_verify", code=start_email_change(client))
    assert "already uses" in act(client, "email_save", new_email="bob@example.com").content.decode()
    assert "already your email" in act(client, "email_save", new_email="mia@example.com").content.decode()


def test_wrong_codes_are_limited_and_then_dead(client, mia):
    code = start_email_change(client)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(credentials.MAX_ATTEMPTS):
        act(client, "email_verify", code=wrong)
    r = act(client, "email_verify", code=code)
    assert "expired or was used up" in r.content.decode()
    assert 'name="new_email"' not in client.get(sf("customer_credentials")).content.decode()


def test_code_expires(client, mia):
    code = start_email_change(client)
    VerificationCode.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    act(client, "email_verify", code=code)
    assert 'name="new_email"' not in client.get(sf("customer_credentials")).content.decode()


def test_code_is_stored_hashed_only(client, mia):
    code = start_email_change(client)
    row = VerificationCode.objects.get()
    assert code not in row.code_hash and len(row.code_hash) == 64 and row.sent_to == "mia@example.com"


def test_new_code_replaces_old_and_resend_is_rate_limited(client, mia):
    first = start_email_change(client)
    n = len(mail.outbox)
    r = act(client, "email_send")  # straight away: refused
    assert "just sent" in r.content.decode() and len(mail.outbox) == n
    VerificationCode.objects.update(created_at=timezone.now() - timedelta(minutes=2))
    second = start_email_change(client)
    act(client, "email_verify", code=first)
    if first != second:
        assert 'name="new_email"' not in client.get(sf("customer_credentials")).content.decode()
    VerificationCode.objects.update(created_at=timezone.now() - timedelta(minutes=2))
    act(client, "email_send")
    VerificationCode.objects.update(created_at=timezone.now() - timedelta(minutes=2))
    r = act(client, "email_send")
    assert "Too many codes" in r.content.decode()


def test_email_change_code_does_not_need_texting(client, mia, settings):
    settings.SMS_PROVIDER = "none"
    act(client, "email_send")
    assert VerificationCode.objects.count() == 1 and mail.outbox


def test_new_number_text_not_connected_is_never_faked(client, mia, settings):
    settings.SMS_PROVIDER, settings.DEBUG = "none", False
    result = credentials.send_sms("0918 555 0000", "hi")
    assert not result and "not available" in result.message


def test_texting_not_connected_in_development_prints_the_message(settings, capsys):
    settings.SMS_PROVIDER, settings.DEBUG = "none", True
    result = credentials.send_sms("0918 555 0000", "hi")
    assert result.ok and result.dev and "DEV ONLY" in capsys.readouterr().out


# ---------------------------------------------------------------- contact number (code to the email)


def test_phone_change_full_flow(client, mia, texts):
    mail.outbox.clear()
    act(client, "phone_send")
    assert mail.outbox[-1].to == ["mia@example.com"]
    code = last_email_code()
    assert 'name="new_phone"' not in client.get(sf("customer_credentials")).content.decode()
    act(client, "phone_save", new_phone="0918 555 0000")
    assert Customer.objects.get(pk=mia.pk).phone == "0917 123 4567"
    act(client, "phone_verify", code=code)
    texts.clear()
    act(client, "phone_save", new_phone="0918 555 0000")
    assert Customer.objects.get(pk=mia.pk).phone == "0918 555 0000"
    assert texts and texts[-1]["number"] == "639185550000" and "now the contact number" in texts[-1]["message"]
    assert CredentialChange.objects.get(kind="phone").old_value == "0917 123 4567"


# ---------------------------------------------------------------- password


def test_password_change_needs_current_password_first(client, mia):
    act(client, "password_save", new_password=NEW_PW, confirm_password=NEW_PW)
    assert Customer.objects.get(pk=mia.pk).check_password(PW)
    act(client, "password_unlock", current_password="nope")
    act(client, "password_save", new_password=NEW_PW, confirm_password=NEW_PW)
    assert Customer.objects.get(pk=mia.pk).check_password(PW)
    act(client, "password_unlock", current_password=PW)
    r = act(client, "password_save", new_password=NEW_PW, confirm_password="different")
    assert "do not match" in r.content.decode() and Customer.objects.get(pk=mia.pk).check_password(PW)
    act(client, "password_save", new_password=NEW_PW, confirm_password=NEW_PW)
    mia.refresh_from_db()
    assert mia.check_password(NEW_PW) and not mia.check_password(PW)
    change = CredentialChange.objects.get(kind="password")
    assert change.old_password_hash and PW not in change.old_password_hash and NEW_PW not in change.old_password_hash


def test_forgot_password_inside_settings(client, mia):
    mail.outbox.clear()
    act(client, "forgot_send")
    assert mail.outbox[-1].to == ["mia@example.com"]
    code = last_email_code()
    assert 'name="new_password"' not in client.get(sf("customer_credentials")).content.decode()
    act(client, "forgot_save", new_password=NEW_PW, confirm_password=NEW_PW)  # no code yet
    assert Customer.objects.get(pk=mia.pk).check_password(PW)
    act(client, "forgot_verify", code=code)
    act(client, "forgot_save", new_password=NEW_PW, confirm_password=NEW_PW)
    assert Customer.objects.get(pk=mia.pk).check_password(NEW_PW)


def test_forgot_password_from_the_login_page(client, store):
    make_shopper(store, "mia@example.com", username="mia")
    assert "Forgot password" in client.get(sf("customer_login")).content.decode()
    mail.outbox.clear()
    # unknown people get the very same page, and no email
    r = client.post(sf("customer_forgot"), {"action": "start", "identifier": "nobody@example.com"}, follow=True)
    assert "If an account matches" in r.content.decode() and not mail.outbox
    client.post(sf("customer_forgot"), {"action": "restart"})
    r = client.post(sf("customer_forgot"), {"action": "start", "identifier": "MIA"}, follow=True)
    assert "If an account matches" in r.content.decode() and mail.outbox[-1].to == ["mia@example.com"]
    code = last_email_code()
    page = client.get(sf("customer_forgot")).content.decode()
    assert 'name="new_password"' not in page
    r = client.post(sf("customer_forgot"), {"action": "verify", "code": "000000" if code != "000000" else "111111"}, follow=True)
    assert "not right" in r.content.decode()
    client.post(sf("customer_forgot"), {"action": "save", "new_password": NEW_PW, "confirm_password": NEW_PW})
    assert Customer.objects.get(username="mia").check_password(PW)  # code not accepted yet
    client.post(sf("customer_forgot"), {"action": "verify", "code": code})
    assert 'name="new_password"' in client.get(sf("customer_forgot")).content.decode()
    r = client.post(sf("customer_forgot"), {"action": "save", "new_password": NEW_PW, "confirm_password": NEW_PW})
    assert r.status_code == 302 and Customer.objects.get(username="mia").check_password(NEW_PW)
    assert client.post(sf("customer_login"), {"username": "mia", "password": NEW_PW}).status_code == 302


# ---------------------------------------------------------------- login: email or username, and old credentials


def test_shopper_login_accepts_email_or_username(client, store):
    make_shopper(store, "mia@example.com", username="mia")
    for who in ("mia", "MIA", "mia@example.com", "Mia@Example.com"):
        assert client.post(sf("customer_login"), {"username": who, "password": PW}).status_code == 302
        client.post(sf("customer_logout"))


def backdate(kind, days):
    CredentialChange.objects.filter(kind=kind).update(created_at=timezone.now() - timedelta(days=days))


def login(client, who, pw):
    r = client.post(sf("customer_login"), {"username": who, "password": pw})
    return r, (r.content.decode() if r.status_code == 200 else "")


def test_old_username_gets_a_helpful_message_without_revealing_the_new_one(client, mia):
    act(client, "username_unlock", current_password=PW)
    act(client, "username_save", new_username="miafresh")
    client.post(sf("customer_logout"))
    backdate("username", 3)
    r, html = login(client, "mia", PW)
    assert r.status_code == 200
    assert "This username was changed 3 days ago. Please use your new username" in html
    assert "miafresh" not in html
    assert login(client, "miafresh", PW)[0].status_code == 302  # the new one works


def test_old_email_message(client, mia, texts):
    act(client, "email_verify", code=start_email_change(client))
    act(client, "email_save", new_email="newmia@example.com")
    client.post(sf("customer_logout"))
    backdate("email", 1)
    html = login(client, "mia@example.com", PW)[1]
    assert "This email was changed 1 day ago. Please use your new email" in html and "newmia" not in html
    assert login(client, "newmia@example.com", PW)[0].status_code == 302


def test_old_password_message(client, mia):
    act(client, "password_unlock", current_password=PW)
    act(client, "password_save", new_password=NEW_PW, confirm_password=NEW_PW)
    client.post(sf("customer_logout"))
    backdate("password", 2)
    html = login(client, "mia", PW)[1]
    assert "Your password was changed 2 days ago" in html
    assert "Your password was changed" not in login(client, "mia", "just-wrong")[1]  # a random wrong password
    assert login(client, "mia", NEW_PW)[0].status_code == 302


def test_username_and_password_both_changed(client, mia):
    act(client, "username_unlock", current_password=PW)
    act(client, "username_save", new_username="miafresh")
    act(client, "password_unlock", current_password=PW)
    act(client, "password_save", new_password=NEW_PW, confirm_password=NEW_PW)
    client.post(sf("customer_logout"))
    backdate("username", 5)
    backdate("password", 2)
    html = login(client, "mia", PW)[1]  # old username AND old password
    assert "username was changed 5 days ago and your password was changed 2 days ago" in html
    assert "miafresh" not in html
    # old username with the NEW password: only the username message
    assert "This username was changed 5 days ago" in login(client, "mia", NEW_PW)[1]


def test_old_login_hints_do_not_help_strangers(client, mia):
    """Someone who does not know the password learns nothing, even for a username that really was changed."""
    act(client, "username_unlock", current_password=PW)
    act(client, "username_save", new_username="miafresh")
    client.post(sf("customer_logout"))
    plain = login(client, "mia", "guess-guess-1")[1]
    unknown = login(client, "never-existed", "guess-guess-1")[1]
    assert "was changed" not in plain
    for html in (plain, unknown):
        assert "Wrong username, email or password" in html


def test_login_failures_are_throttled(client, store):
    make_shopper(store, "mia@example.com", username="mia")
    for _ in range(15):
        login(client, "mia", "wrong-wrong-1")
    html = login(client, "mia", PW)[1]
    assert "Too many tries" in html


def test_changed_credentials_work_everywhere_at_once(client, store, mia):
    """After a change the old order's email/number are swapped for the new ones."""
    order = Order.objects.create(business=store, customer=mia, name="Mia", phone=mia.phone, email=mia.email,
                                 fulfilment="pickup", notify_via="email,sms")
    credentials.change_email(mia, "newmia@example.com")
    credentials.change_phone(mia, "0918 555 0000")
    order.refresh_from_db()
    assert order.email == "mia@example.com"  # the order itself is unchanged...
    mail.outbox.clear()
    notify.status_changed(order)
    assert mail.outbox[-1].to == ["newmia@example.com"]  # ...but messages go to the new address
    sms = OutboundMessage.objects.filter(channel="sms").first()
    assert sms.recipient == "0918 555 0000"
    # an address typed on purpose for someone else is left alone
    gift = Order.objects.create(business=store, customer=mia, name="Gift", phone="0999 111 2222", email="friend@example.com",
                                fulfilment="pickup", notify_via="email")
    mail.outbox.clear()
    notify.status_changed(gift)
    assert mail.outbox[-1].to == ["friend@example.com"]


# ---------------------------------------------------------------- owner login


def test_owner_logs_in_with_email_username_or_business_name(client, store):
    User = get_user_model()
    user = User.objects.create_user(username="ownerlogin", email="boss@example.com", password=PW)
    biz = Business.objects.create(owner=user, name="Boss Shop", slug="boss-shop", email="contact@bossshop.example", contact_number="0917 000 1111")
    from dashboard.permissions import OWNER_GROUP
    from django.contrib.auth.models import Group
    user.groups.add(Group.objects.get_or_create(name=OWNER_GROUP)[0])
    for who in ("boss@example.com", "BOSS@example.com", "ownerlogin", "Boss Shop", "contact@bossshop.example"):
        client.post(reverse_owner_logout()) if False else None
        client.logout()
        r = client.post("/owner/login/", {"username": who, "password": PW})
        assert r.status_code == 302 and "_auth_user_id" in client.session, who
    client.logout()
    r = client.post("/owner/login/", {"username": "boss@example.com", "password": "wrong"})
    assert r.status_code == 200


def reverse_owner_logout():
    return "/owner/logout/"


# ---------------------------------------------------------------- preferences


def test_preferences_page_lists_the_switches(client, mia):
    html = client.get(sf("customer_preferences")).content.decode()
    for text in ("Order updates by email", "Order updates by text message", "Promotions and new products"):
        assert text in html
    assert "Messenger" not in html.split("sf-pref-list")[1].split("</ul>")[0]  # hidden until Messenger is connected
    assert "Save preferences" in html and "<noscript>" in html  # only needed without JavaScript


def toggle(client, name, value):
    return client.post(sf("customer_preferences"), {"name": name, "value": value}, headers={"x-requested-with": "XMLHttpRequest"})


def test_each_switch_saves_immediately(client, mia):
    r = toggle(client, "pref_order_sms", "off")
    assert r.json() == {"ok": True, "name": "pref_order_sms", "on": False}
    assert Customer.objects.get(pk=mia.pk).pref_order_sms is False
    toggle(client, "pref_order_sms", "on")
    assert Customer.objects.get(pk=mia.pk).pref_order_sms is True
    assert toggle(client, "is_active", "off").status_code == 400  # only real preferences can be set
    assert toggle(client, "pref_order_messenger", "off").status_code == 400  # Messenger not connected
    assert Customer.objects.get(pk=mia.pk).is_active


def test_preferences_without_javascript(client, mia):
    r = client.post(sf("customer_preferences"), {"pref_news": "on"})
    assert r.status_code == 302
    mia.refresh_from_db()
    assert (mia.pref_news, mia.pref_order_email, mia.pref_order_sms) == (True, False, False)


def test_messenger_switch_appears_when_connected(client, mia, settings):
    settings.META_PAGE_ACCESS_TOKEN = "x"
    assert "Order updates on Facebook Messenger" in client.get(sf("customer_preferences")).content.decode()
    assert toggle(client, "pref_order_messenger", "off").status_code == 200


def make_order(store, customer, via="email,sms"):
    return Order.objects.create(business=store, customer=customer, name="Mia", phone=customer.phone, email=customer.email,
                                fulfilment="pickup", notify_via=via)


def test_order_emails_follow_the_preference(client, store, mia, texts):
    order = make_order(store, mia)
    mail.outbox.clear()
    notify.status_changed(order)
    assert len(mail.outbox) == 1 and texts  # on: both go out
    texts.clear(); mail.outbox.clear()
    toggle(client, "pref_order_email", "off")
    order = Order.objects.get(pk=order.pk)
    notify.status_changed(order)  # takes effect at once, also for this order that already exists
    assert not mail.outbox and texts
    texts.clear()
    toggle(client, "pref_order_sms", "off")
    notify.status_changed(Order.objects.get(pk=order.pk))
    assert not mail.outbox and not texts
    assert mia.notifications.count() >= 3  # the bell in the store header still shows them


def test_guest_orders_are_not_affected(store):
    guest = Order.objects.create(business=store, name="Guest", phone="0917 000 0000", email="guest@example.com",
                                 fulfilment="pickup", notify_via="email")
    mail.outbox.clear()
    notify.status_changed(guest)
    assert len(mail.outbox) == 1


def test_security_messages_ignore_preferences(client, mia, texts):
    for name in ("pref_order_email", "pref_order_sms", "pref_news"):
        toggle(client, name, "off")
    mail.outbox.clear()
    act(client, "phone_send")
    assert mail.outbox and "verification code" in mail.outbox[-1].subject.lower()
    credentials.change_password(Customer.objects.get(pk=mia.pk), NEW_PW)
    assert any("password was changed" in m.subject.lower() for m in mail.outbox)


def test_store_news_only_goes_to_shoppers_who_want_it(client, store, mia):
    bob = make_shopper(store, "bob@example.com", username="bob")
    bob.pref_news = False
    bob.save()
    make_shopper(store, "cat@example.com", username="cat")
    mail.outbox.clear()
    sent, failed = news.send_store_news(store, "Sale!", "20% off this weekend.")
    assert (sent, failed) == (2, 0)
    assert sorted(m.to[0] for m in mail.outbox) == ["cat@example.com", "mia@example.com"]
    assert "Switch them off" in mail.outbox[0].body
    toggle(client, "pref_news", "off")
    mail.outbox.clear()
    assert news.send_store_news(store, "Sale!", "x")[0] == 1


def test_checkout_email_box_follows_preference(client, store, mia):
    toggle(client, "pref_order_email", "off")
    from decimal import Decimal
    from catalog.models import Category, Product, Variant
    cat = Category.objects.create(name="PAPER", slug="paper", business=store)
    p = Product.objects.create(name="BOND PAPER", slug="bond-paper", category=cat, business=store)
    v = Variant.objects.create(product=p, pack_unit="1 REAM", pack_price=Decimal("100.00"), piece_price=Decimal("2.00"))
    client.post(sf("cart_add"), {"variant": v.pk, "mode": "pack", "qty": 1})
    form = client.get(sf("checkout")).context["form"]
    assert form.initial["notify_via"] == []


# ---------------------------------------------------------------- pop-ups (modals)


def test_credentials_page_has_four_buttons_and_popups_not_collapsibles(client, mia):
    html = client.get(sf("customer_credentials")).content.decode()
    assert "<details" not in html
    for flow in ("username", "email", "phone", "password"):
        assert f'data-bs-target="#modal-{flow}"' in html and f'id="modal-{flow}"' in html
    for label in ("Change username", "Change email", "Change contact number", "Change password"):
        assert label in html
    assert "modal-" + "username" in html and 'new bootstrap.Modal' not in html  # nothing opens by itself


def test_popup_opens_by_itself_after_a_step_and_shows_messages_inside(client, mia, texts):
    r = act(client, "email_send")  # follows the redirect
    html = r.content.decode()
    assert 'getElementById("modal-email")' in html
    modal = html[html.index('id="modal-email"'):html.index('id="modal-phone"')]
    assert "We emailed a 6-digit code" in modal and 'name="code"' in modal
    assert "sf-toast sf-toast-" not in html  # the message is in the pop-up, not a page toast


def test_wrong_code_error_is_inside_the_popup(client, mia):
    start_email_change(client)
    html = act(client, "email_verify", code="000000" if True else "").content.decode()
    modal = html[html.index('id="modal-email"'):html.index('id="modal-phone"')]
    assert "not right" in modal or "expired" in modal


def test_success_is_shown_in_the_popup_with_done_button(client, mia):
    act(client, "username_unlock", current_password=PW)
    r = act(client, "username_save", new_username="miafresh")
    html = r.content.decode()
    modal = html[html.index('id="modal-username"'):html.index('id="modal-email"')]
    assert "Your username was changed" in modal and ">Done<" in modal and 'name="new_username"' not in modal
    assert 'getElementById("modal-username")' in html


def test_forgot_password_lives_in_the_password_popup(client, mia):
    html = client.get(sf("customer_credentials")).content.decode()
    modal = html[html.index('id="modal-password"'):]
    assert "Forgot password? Email me a code" in modal


def test_settings_card_has_one_fixed_layout_on_every_tab(client, mia):
    pages = [client.get(sf(n)).content.decode() for n in ("customer_account", "customer_credentials", "customer_preferences")]
    for html in pages:
        assert 'class="sf-auth-card-sf sf-auth-card-wide sf-compact sf-settings"' in html
        assert html.count("sf-set-actions") == 1 and "Keep Shopping" in html
