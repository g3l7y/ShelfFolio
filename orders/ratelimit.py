"""Small spam guard for public forms: a per-visitor counter kept in Django's cache.

The visitor is identified by the connection address. (Behind a proxy, configure the proxy to pass
the real address as REMOTE_ADDR; ShelfFolio does not trust X-Forwarded-For on its own.)
The default cache is per-process memory, which is enough for one server; use a shared cache
(database or Redis) if the site runs on several.
"""

from django.core.cache import cache


def client_id(request):
    return request.META.get("REMOTE_ADDR", "unknown")


def too_many(request, scope, limit, window_seconds):
    """Count this request; True once the visitor has made more than `limit` in the window."""
    key = f"rl:{scope}:{client_id(request)}"
    cache.add(key, 0, window_seconds)
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, window_seconds)
        count = 1
    return count > limit
