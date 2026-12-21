"""Local JSON for the address dropdowns. It reads the bundled PSGC lists: no outside service."""

from django.http import JsonResponse
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_GET

from . import psgc

# The lists change a few times a year at most, so browsers may keep an answer for a day.
cacheable = cache_control(public=True, max_age=86400)


@require_GET
@cacheable
def provinces(request):
    return JsonResponse({"provinces": psgc.provinces()})


@require_GET
@cacheable
def cities(request):
    """Cities and municipalities of ?province=..., or an empty list when it is unknown."""
    return JsonResponse({"cities": psgc.cities(request.GET.get("province", ""))})


@require_GET
@cacheable
def barangays(request):
    """Barangays of ?city=... in ?province=..., or an empty list when they do not go together."""
    return JsonResponse({"barangays": psgc.barangays(request.GET.get("province", ""),
                                                      request.GET.get("city", ""))})
