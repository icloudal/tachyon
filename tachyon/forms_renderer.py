"""Formular-Renderer: Hilfetexte stehen hinter einem Info-Symbol neben der Beschriftung statt als Text unter dem
Feld (Checkboxen behalten ihre kurze Beschreibung). Für Screenreader bleibt der Text per aria-describedby lesbar"""

from django.forms.renderers import TemplatesSetting


class TachyonFormRenderer(TemplatesSetting):
    field_template_name = "ui/field.html"
