from django import template
from django.utils.text import slugify

from accounts import socials

register = template.Library()


@register.filter
def social_icon(label):
    """The icon font name for a button label: {{ label|social_icon }} -> "instagram"."""
    return socials.icon_for(label)


@register.filter
def social_slug(label):
    return slugify(label)
