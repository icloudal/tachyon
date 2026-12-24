"""Form renderer: help texts are behind an info symbol next to the label instead of as text below the field (checkboxes
keep their short description). For screen readers the text stays readable through aria-describedby"""

from django.forms.renderers import TemplatesSetting


class TachyonFormRenderer(TemplatesSetting):
    field_template_name = "ui/field.html"
