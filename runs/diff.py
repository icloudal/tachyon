"""Classify the output of a job line by line

A diff has several lines: "-rw-r--r--" at the start is only a removed line within a diff. Therefore the class
remembers whether a diff is going on"""

from ui.templatetags.ui import line_class

# This many lines back are searched for a diff that is still going on when the output is loaded in parts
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
        # Result, next task or message: the diff is over. Its lines start with +, - or a space
        if cls != "l-text" and not text.startswith(("+", "-", " ")):
            self.open = False
        if not self.open:
            return cls
        if text.startswith("--- "):  # next file in the same task
            return "l-diff"
        return {"+": "l-add", "-": "l-del", "\\": "l-diff"}.get(text[:1], "l-text")


def classify(run_id: int, rows: list[tuple[int, str]]) -> list[tuple[int, str, str]]:
    """(number, text, CSS class) for consecutive lines of a job"""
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
