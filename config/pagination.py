from django.core.paginator import Paginator


def paginate_list(request, queryset, sizes=(10, 20), param="page"):
    try:
        default = sizes[-1] if request.COOKIES.get("sf-list-density") == "comfortable" else sizes[0]
        size = int(request.GET.get("per_page", default))
    except (TypeError, ValueError):
        size = sizes[0]
    if size not in sizes:
        size = sizes[0]
    page = Paginator(queryset, size).get_page(request.GET.get(param))
    page.available_sizes = sizes
    return page
