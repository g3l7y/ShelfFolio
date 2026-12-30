"""What the site can tell about email: is it really connected or only printing in the server window?"""

from django.conf import settings


def email_status():
    """(state, text) for real email. Reads only the real settings; 'connected' means a password is set."""
    smtp = settings.EMAIL_BACKEND.endswith("smtp.EmailBackend")
    if smtp and settings.EMAIL_HOST and settings.EMAIL_HOST_USER and settings.EMAIL_HOST_PASSWORD:
        return "connected", f"Connected: emails are sent from {settings.EMAIL_HOST_USER} through {settings.EMAIL_HOST}. Use \"Send Test\" to check it."
    if settings.EMAIL_HOST_USER and not settings.EMAIL_HOST_PASSWORD:
        return "partial", f"Not finished: {settings.EMAIL_HOST_USER} is set but the Gmail app password is missing in the .env file (EMAIL_HOST_PASSWORD). Until then emails only print in the server window and are NOT sent. Steps: docs/gmail-setup.md."
    return "off", "Not connected: emails are NOT sent. They only print in the server window. Set up Gmail in the .env file (docs/gmail-setup.md)."
