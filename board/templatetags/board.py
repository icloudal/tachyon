from zlib import crc32

from django import template

register = template.Library()


@register.filter
def hue(value) -> int:
    """Feste Farbe (1 bis 15) für ein Label oder eine Person"""
    return crc32(str(value).encode()) % 15 + 1


@register.filter
def initials(user) -> str:
    """«Anna Muster» wird AM, «anna» wird AN"""
    words = str(user).replace(".", " ").replace("_", " ").split()
    return ("".join(w[0] for w in words[:2]) if len(words) > 1 else str(user)[:2]).upper()
