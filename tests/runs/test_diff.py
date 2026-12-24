"""Colors in the diff of the job output"""

from django.urls import reverse

from runs.diff import Classifier
from runs.models import Run, RunLine

from .conftest import PW
from .test_views import tpl  # noqa: F401

DIFF = [
    "TASK [firewall] ****",
    "--- before: /etc/x",
    "+++ after: /etc/x",
    "@@ -1,2 +1,3 @@",
    " stays",
    "-alt",
    "- entry of a list",
    "+new",
    "",
    "\\ No newline at end of file",
    "changed: [web01]",
    "-rw-r--r-- 1 root",
    "+ set -x",
]
KINDS = "l-task l-diff l-diff l-hunk l-text l-del l-del l-add l-text l-diff l-changed l-text l-text".split()


def test_only_lines_inside_a_diff_get_colors():
    kind = Classifier()
    assert [kind(t) for t in DIFF] == KINDS


def test_page_and_live_output_use_the_same_classes(client, tpl):  # noqa: F811
    assert client.login(username="owner", password=PW)
    run = Run.objects.create(project=tpl.project, template=tpl, status=Run.Status.SUCCESS, line_count=len(DIFF))
    RunLine.objects.bulk_create([RunLine(run=run, n=i, text=t) for i, t in enumerate(DIFF, 1)])
    page = client.get(reverse("runs:detail", args=[tpl.project.slug, run.pk])).content.decode()
    assert 'class="ln l-add" data-n="8"' in page and 'class="ln l-text" data-n="12"' in page
    # Loaded later from line 5 on, in the middle of the diff
    part = client.get(reverse("runs:lines", args=[tpl.project.slug, run.pk]) + "?after=5").content.decode()
    assert 'class="ln l-del" data-n="6"' in part and 'class="ln l-del" data-n="7"' in part
    assert 'class="ln l-text" data-n="12"' in part
