from django import template
from django.contrib.staticfiles import finders

register = template.Library()


@register.inclusion_tag("backups/_icon.html")
def target_icon(kind: str) -> dict:
    """Symbol einer Art. Ein Logo des Anbieters in static/brand/targets (aws.svg, r2.png …) geht vor"""
    for ending in ("svg", "png"):
        path = f"brand/targets/{kind}.{ending}"
        if finders.find(path):
            return {"kind": kind, "logo": path}
    return {"kind": kind, "logo": ""}
