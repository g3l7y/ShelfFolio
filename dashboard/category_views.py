"""The Categories page: add, rename, reorder and delete the store's categories."""

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from catalog.importer import make_unique_slug
from catalog.models import Category

from .permissions import owner_required

MAX_NAME = 120


def _mine(request):
    return Category.objects.filter(business=request.business)


def _clean_name(request, current=None):
    """The typed name, or None (with a message) when it is empty or already used."""
    name = " ".join(request.POST.get("name", "").split())[:MAX_NAME]
    if not name:
        messages.error(request, "Type a category name.")
        return None
    others = _mine(request).filter(name__iexact=name)
    if current is not None:
        others = others.exclude(pk=current.pk)
    if others.exists():
        messages.error(request, f"You already have a category called {name}.")
        return None
    return name


@owner_required
def category_list(request):
    if request.method == "POST":
        name = _clean_name(request)
        if name:
            Category.objects.create(
                business=request.business,
                name=name,
                slug=make_unique_slug(Category, name, business=request.business),
                sort_order=max((c.sort_order for c in _mine(request)), default=0) + 1,
            )
            messages.success(request, f"Added {name}.")
        return redirect("owner:categories")
    categories = _mine(request).annotate(
        n_products=Count("products"),
        n_removed=Count("products", filter=Q(products__is_active=False)),
    ).order_by("sort_order", "name")
    return render(request, "owner/categories.html", {"categories": categories})


@owner_required
@require_POST
def category_rename(request, pk):
    category = get_object_or_404(_mine(request), pk=pk)
    name = _clean_name(request, category)
    if name and name != category.name:
        category.name = name  # the web address (slug) stays, so shared links keep working
        category.save(update_fields=["name"])
        messages.success(request, f"Renamed to {name}.")
    return redirect("owner:categories")


@owner_required
@require_POST
def category_move(request, pk):
    category = get_object_or_404(_mine(request), pk=pk)
    ordered = list(_mine(request).order_by("sort_order", "name"))
    here = ordered.index(category)
    there = here + (-1 if request.POST.get("direction") == "up" else 1)
    if 0 <= there < len(ordered):
        ordered[here], ordered[there] = ordered[there], ordered[here]
        for position, row in enumerate(ordered, start=1):
            row.sort_order = position
        Category.objects.bulk_update(ordered, ["sort_order"])
    return redirect("owner:categories")


@owner_required
@require_POST
def category_delete(request, pk):
    category = get_object_or_404(_mine(request), pk=pk)
    with transaction.atomic():
        products = category.products.all()
        if products.exists():
            move_to = request.POST.get("move_to", "")
            target = (
                _mine(request).exclude(pk=category.pk).filter(pk=move_to).first()
                if move_to.isdigit()
                else None
            )
            if target is None:
                messages.error(request, "Choose which category gets its products first.")
                return redirect("owner:categories")
            clash = target.products.filter(name__in=products.values("name")).first()
            if clash:
                messages.error(
                    request,
                    f"{target.name} already has a product called {clash.name}. Rename one first.",
                )
                return redirect("owner:categories")
            products.update(category=target)
        name = category.name
        category.delete()
    messages.success(request, f"Deleted {name}.")
    return redirect("owner:categories")
