import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def _fresh_cache():
    """Rate limits and login throttles live in the cache; every test starts clean."""
    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def _no_real_sms(settings):
    """A developer's .env may hold live Semaphore details; tests must never text anyone.
    A test that needs SMS settings sets them itself, after this runs."""
    settings.SMS_PROVIDER = "none"
    settings.SEMAPHORE_API_KEY = ""
    settings.SEMAPHORE_SENDER_NAME = ""
