"""One-time setup of the shop's Facebook Page, using the META_ keys in .env.

Adds the Get Started button (without it Meta does not pass on the order's link code from a first
chat), subscribes the Page to the webhook events and creates the order-update template.
"""

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from orders import channels

BODY = ("Update on your order {{1}}. Status: {{2}}. "
        "See your items and details at {{3}} . Thank you for ordering with us.")


def steps():
    page = settings.META_PAGE_ID
    example = ["EJ-1001", "Packed", "https://example.com/order"]
    return [
        ("Get Started button", "me/messenger_profile", {"get_started": {"payload": "GET_STARTED"}}),
        ("Webhook events", f"{page}/subscribed_apps",
         {"subscribed_fields": "messages,messaging_postbacks,messaging_referrals"}),
        ("Order update template", f"{page}/message_templates", {
            "name": settings.META_UTILITY_TEMPLATE, "language": settings.META_UTILITY_LANGUAGE,
            "category": "UTILITY",
            "components": [{"type": "BODY", "text": BODY, "example": {"body_text": [example]}}]}),
    ]


class Command(BaseCommand):
    help = "Prepare the Facebook Page for Messenger order updates (run once)."

    def handle(self, *args, **options):
        if not (settings.META_PAGE_ACCESS_TOKEN and settings.META_PAGE_ID):
            raise CommandError("Put META_PAGE_ACCESS_TOKEN and META_PAGE_ID in .env first.")
        for label, path, payload in steps():
            try:
                r = requests.post(channels.graph_url(path), json=payload, timeout=20,
                                  params={"access_token": settings.META_PAGE_ACCESS_TOKEN})
                data = r.json()
            except (requests.RequestException, ValueError) as exc:
                self.stdout.write(self.style.ERROR(f"{label}: could not reach Meta ({type(exc).__name__})"))
                continue
            if r.status_code == 200:
                self.stdout.write(self.style.SUCCESS(f"{label}: done {data.get('status', '')}".strip()))
            else:
                message = channels._clean_error(str(data.get("error", {}).get("message", r.status_code)))
                self.stdout.write(self.style.ERROR(f"{label}: Meta refused: {message}"))
