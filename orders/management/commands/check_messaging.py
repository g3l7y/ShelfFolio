"""Ask Meta whether the keys in .env really work. Sends nothing to customers."""

import requests
from django.conf import settings
from django.core.management.base import BaseCommand

from orders import channels


class Command(BaseCommand):
    help = "Check the Meta (Messenger) keys in .env against the real service."

    def handle(self, *args, **options):
        for channel in ("messenger",):
            state, text = channels.status(channel)
            self.stdout.write(f"{channel}: {state} - {text}")
        if settings.META_PAGE_ACCESS_TOKEN:
            try:
                r = requests.get(channels.graph_url("me"), params={"fields": "id,name", "access_token": settings.META_PAGE_ACCESS_TOKEN}, timeout=8)
                data = r.json()
                if r.status_code == 200:
                    self.stdout.write(self.style.SUCCESS(f"Meta token works for page: {data.get('name')} (id {data.get('id')})."))
                    if settings.META_PAGE_ID and settings.META_PAGE_ID != data.get("id"):
                        self.stdout.write(self.style.WARNING("META_PAGE_ID does not match the page this token belongs to."))
                else:
                    self.stdout.write(self.style.ERROR(f"Meta refused the token: {data.get('error', {}).get('message', r.status_code)}"))
            except (requests.RequestException, ValueError) as exc:
                self.stdout.write(self.style.ERROR(f"Could not reach Meta: {type(exc).__name__}"))
