from django import template
from django.contrib.staticfiles import finders

register = template.Library()


@register.inclusion_tag("backups/_icon.html")
def target_icon(kind: str) -> dict:
    """Icon of a kind. A provider logo in static/brand/targets (aws.svg, r2.png …) takes precedence"""
    for ending in ("svg", "png"):
        path = f"brand/targets/{kind}.{ending}"
        if finders.find(path):
            return {"kind": kind, "logo": path}
    return {"kind": kind, "logo": ""}
