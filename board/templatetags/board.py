from zlib import crc32

from django import template

register = template.Library()


@register.filter
def hue(value) -> int:
    """Fixed color (1 to 15) for a label or a person"""
    return crc32(str(value).encode()) % 15 + 1


@register.filter
def initials(user) -> str:
    """ "Anna Smith" becomes AS, "anna" becomes AN"""
    words = str(user).replace(".", " ").replace("_", " ").split()
    return ("".join(w[0] for w in words[:2]) if len(words) > 1 else str(user)[:2]).upper()
