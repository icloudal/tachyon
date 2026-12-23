"""Ausgabe eines Jobs Zeile für Zeile einordnen

Ein Diff hat mehrere Zeilen: «-rw-r--r--» am Anfang ist nur innerhalb eines Diffs eine entfernte Zeile. Darum merkt sich
die Klasse, ob gerade ein Diff läuft
"""

from ui.templatetags.ui import line_class

# So viele Zeilen zurück wird gesucht, ob ein Diff noch läuft, wenn die Ausgabe in Teilen geladen wird
LOOK_BACK = 300


class Classifier:
    def __init__(self, before=()):
        self.open = False
        for text in before:
            self(text)

    def __call__(self, text: str) -> str:
        cls = line_class(text)
        if text.startswith(("+++ ", "@@ ")):
            self.open = True
            return "l-hunk" if text.startswith("@@") else "l-diff"
        if text.startswith("--- ") and not self.open:
            return "l-diff"
        # Ergebnis, nächster Task oder Meldung: der Diff ist zu Ende. Seine Zeilen beginnen mit +, - oder Leerzeichen
        if cls != "l-text" and not text.startswith(("+", "-", " ")):
            self.open = False
        if not self.open:
            return cls
        if text.startswith("--- "):  # nächste Datei im selben Task
            return "l-diff"
        return {"+": "l-add", "-": "l-del", "\\": "l-diff"}.get(text[:1], "l-text")


def classify(run_id: int, rows: list[tuple[int, str]]) -> list[tuple[int, str, str]]:
    """(Nummer, Text, CSS-Klasse) für aufeinanderfolgende Zeilen eines Jobs"""
    from runs.models import RunLine

    if not rows:
        return []
    first = rows[0][0]
    before = []
    if first > 1:
        earlier = RunLine.objects.filter(run_id=run_id, n__lt=first, n__gte=first - LOOK_BACK)
        before = earlier.order_by("n").values_list("text", flat=True)
    kind = Classifier(before)
    return [(n, text, kind(text)) for n, text in rows]
