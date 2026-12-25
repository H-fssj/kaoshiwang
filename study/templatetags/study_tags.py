from django import template

from study.services.presentation import plain_excerpt, render_markdown

register = template.Library()


@register.filter
def markdown(value):
    return render_markdown(value)


@register.filter
def plain_text(value, length=80):
    return plain_excerpt(value, int(length))


@register.filter
def get_item(mapping, key):
    if isinstance(mapping, dict):
        return mapping.get(key)
    return None


@register.filter
def in_list(value, container):
    return value in (container or [])
