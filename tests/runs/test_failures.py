"""Karte «Was ist schiefgelaufen» auf der Job-Seite"""

import json

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from runs.failures import MAX_MESSAGE, failures
from runs.models import Run, RunLine

from .conftest import PW
from .test_views import runner_user, tpl  # noqa: F401

CARD = "fail-card"


def make(tpl, output, status=Run.Status.FAILED, **kw):  # noqa: F811
    lines = output.strip("\n").split("\n") if isinstance(output, str) else output
    run = Run.objects.create(
        project=tpl.project, template=tpl, template_name="T", mode="run", status=status, line_count=len(lines), **kw
    )
    RunLine.objects.bulk_create([RunLine(run=run, n=i, text=t) for i, t in enumerate(lines, 1)])
    return run


def fatal(host, kind="FAILED", **data):
    return f"fatal: [{host}]: {kind}! => {json.dumps(data)}"


def entries(run):
    result = failures(run)
    return result["entries"] if result else []


def page(client, run, name="detail"):
    client.login(username="runner", password=PW)
    return client.get(reverse(f"runs:{name}", args=["web", run.pk])).content.decode()


def test_groups_same_message_with_task_and_line(tpl):  # noqa: F811
    run = make(
        tpl,
        [
            "TASK [nginx : Prüfen [neu]] ******",
            fatal("a", msg="kaputt", cmd="geheim-roh"),
            "ok: [x]",
            fatal("b -> c", msg="kaputt"),
            fatal("d", msg="anders"),
            "RUNNING HANDLER [Neustart] ****",
            fatal("e", msg="kaputt"),
        ],
    )
    first, second = entries(run)
    assert first["message"] == "kaputt" and first["hosts"] == ["a", "b", "e"]
    assert first["tasks"] == ["nginx : Prüfen [neu]", "Neustart"] and (first["n"], first["last"]) == (2, 7)
    assert second["message"] == "anders" and second["n"] == 5


def test_ignored_errors_are_left_out(tpl):  # noqa: F811
    run = make(
        tpl,
        [
            "TASK [Einzeln] ***",
            fatal("a", msg="egal"),
            "...ignoring",
            fatal("b", msg="echt"),
            # Schleife: Einträge der Hosts gemischt, «...ignoring» gilt für alle Einträge von a
            "TASK [Schleife] ***",
            'failed: [a] (item=1) => {"msg": "a eins"}',
            'failed: [c] (item=1) => {"msg": "c eins"}',
            'failed: [a] (item=2) => {"msg": "a zwei"}',
            "...ignoring",
            fatal("c", msg="One or more items failed"),
        ],
    )
    assert [(e["message"], e["hosts"]) for e in entries(run)] == [("echt", ["b"]), ("c eins", ["c"])]


def test_only_ignored_errors_show_no_card(tpl, client, runner_user):  # noqa: F811
    run = make(tpl, ["TASK [x] ***", "[ERROR]: Task failed: egal", fatal("a", msg="egal"), "...ignoring"])
    assert failures(run) is None
    assert CARD not in page(client, run)


def test_rescued_errors_are_left_out(tpl):  # noqa: F811
    lines = ["TASK [Eins] ***", fatal("a", msg="gerettet"), fatal("b", msg="gerettet")]
    lines += ["TASK [Zwei] ***", fatal("a", msg="echt")]
    stats = {"a": {"rescued": 1, "failed": 1}, "b": {"rescued": 1, "failed": 0}}
    assert [(e["message"], e["hosts"]) for e in entries(make(tpl, lines, stats=stats))] == [("echt", ["a"])]


def test_unreachable_grouped_despite_addresses_and_hint_once(tpl, client, runner_user):  # noqa: F811
    msg = "Failed to connect to the host via ssh: ssh: connect to host {} port 22: Connection timed out"
    lines = ["TASK [Gathering Facts] ***"]
    lines += [fatal(f"web{i}", "UNREACHABLE", msg=msg.format(f"10.0.0.{i}"), unreachable=True) for i in range(1, 4)]
    run = make(tpl, lines)
    (entry,) = entries(run)
    assert entry["hosts"] == ["web1", "web2", "web3"] and entry["message"] == msg.format("10.0.0.1")
    html = page(client, run)
    assert html.count("Connection timed out: ansible_host") == 1 and "hint-card" not in html


def test_stderr_instead_of_generic_message(tpl):  # noqa: F811
    lines = ["TASK [a] ***", fatal("x", msg="non-zero return code", rc=1, stderr="nginx: [emerg] Fehler", stdout="s")]
    lines += ["TASK [b] ***", fatal("y", msg="non-zero return code", stderr="", stdout="")]
    lines += ["TASK [c] ***", fatal("z", msg="non-zero return code", stderr="", stdout="")]
    lines += ["TASK [d] ***", fatal("z", censored="hidden due to no_log")]
    trace = "Traceback (most recent call last):\n  File x\nValueError: Ursache"
    lines += ["TASK [e] ***", fatal("z", msg="MODULE FAILURE: See stdout/stderr", module_stderr=trace)]
    *messages, cause = [e["message"] for e in entries(make(tpl, lines))]
    assert cause.startswith("ValueError: Ursache\nTraceback")
    assert messages == ["nginx: [emerg] Fehler"] + ["non-zero return code"] * 2 + ["hidden due to no_log"]


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ('{"changed": false, "msg": "Zeile 1\\nmit \\"Zitat\\" und abgeschn', 'Zeile 1\nmit "Zitat" und abgeschn'),
        ('{"msg": "am Escape abgeschnitten\\u00', "am Escape abgeschnitten"),
        ('{"msg": "am Backslash\\', "am Backslash"),
        ('{"changed": false, kaputt, "stderr": "nur stderr"}', "nur stderr"),
        ('{"msg": ["eins", "zwei"]}', "eins\nzwei"),
        ('{"msg": "farbig \\u001b[31mrot\\u001b[0m\\u0000"}', "farbig rot"),
        ('{"cmd": "ohne Meldung', ""),
        ("[1, 2]", ""),
        ("[" * 9000, ""),
        ("", ""),
    ],
)
def test_broken_json(tpl, client, runner_user, data, expected):  # noqa: F811
    run = make(tpl, ["TASK [x] ***", f"fatal: [a]: FAILED! => {data}"])
    (entry,) = entries(run)
    assert entry["message"] == expected
    if not expected:
        assert "Keine lesbare Meldung" in page(client, run)


def test_multiline_results_vvv_yaml_and_adhoc(tpl):  # noqa: F811
    vvv = ["TASK [x] ***", "fatal: [a]: FAILED! => {", '    "changed": false,', '    "msg": "aus vvv"', "}"]
    vvv += ["ok: [b] => {", '    "msg": "gehört nicht dazu"', "}"]
    assert [e["message"] for e in entries(make(tpl, vvv))] == ["aus vvv"]
    yml = [
        "TASK [x] ***",
        "fatal: [a]: FAILED! => ",
        "    changed: false",
        "    msg: |-",
        "        eins",
        "        zwei",
    ]
    assert [e["message"] for e in entries(make(tpl, yml))] == ["eins\nzwei"]
    adhoc = ["a | UNREACHABLE! => {", '    "msg": "weg"', "}", "b | FAILED | rc=1 >>", "Ausgabe", "c | SUCCESS => {"]
    found = entries(make(tpl, adhoc, adhoc={"module": "command"}))
    assert [(e["message"], e["hosts"], e["tasks"]) for e in found] == [
        ("weg", ["a"], ["command"]),
        ("Ausgabe", ["b"], ["command"]),
    ]


def test_output_is_escaped_and_masks_stay(tpl, client, runner_user):  # noqa: F811
    evil = "<script>alert(1)</script>"
    lines = [f"TASK [{evil}] ***", fatal('"><img src=x>', msg=f"{evil} token=***")]
    run = make(tpl, lines)
    for html in (page(client, run), page(client, run, "status")):
        assert CARD in html and "&lt;script&gt;alert(1)&lt;/script&gt; token=***" in html
        assert "<script>alert" not in html and "<img src=x" not in html


def test_limits_hosts_groups_and_length(tpl, client, runner_user):  # noqa: F811
    lines = ["TASK [x] ***"] + [fatal(f"h{i}", msg="gleich") for i in range(8)]
    lines += [fatal("z", msg=f"Meldung {i}") for i in range(6)] + [fatal("z", msg="x" * 6000)]
    lines[10] = fatal("z", msg="y" * 6000)
    run = make(tpl, lines)
    result = failures(run)
    assert len(result["entries"]) == 5 and result["more"] == 3
    first = result["entries"][0]
    assert first["hosts"] == ["h0", "h1", "h2", "h3", "h4"] and first["more_hosts"] == 3
    assert max(len(e["message"]) for e in result["entries"]) == MAX_MESSAGE + 2
    html = page(client, run)
    assert "<b>+3</b>" in html and "3 weitere Fehlermeldungen" in html


@pytest.mark.parametrize("status", ["success", "canceled", "running"])
def test_no_card_unless_failed(tpl, client, runner_user, status):  # noqa: F811
    run = make(tpl, ["TASK [x] ***", fatal("a", msg="Connection timed out")], status=status)
    assert failures(run) is None
    html = page(client, run)
    assert CARD not in html and 'id="run-failures"' in html
    # Abgebrochene Jobs behalten die bisherige Diagnose
    assert ("hint-card" in html) == (status == "canceled")


def test_status_endpoint_delivers_card_out_of_band(tpl, client, runner_user):  # noqa: F811
    run = make(tpl, ["TASK [x] ***", fatal("a", msg="kaputt")], status=Run.Status.RUNNING)
    assert CARD not in page(client, run, "status")
    Run.objects.filter(pk=run.pk).update(status=Run.Status.FAILED)
    html = page(client, run, "status")
    assert '<div id="run-failures" hx-swap-oob="true"><section class="card fail-card">' in html
    assert 'data-log-line="2"' in html


def test_runner_error_shown_once_with_line_and_hint(tpl, client, runner_user):  # noqa: F811
    error = "git: ssh: Could not resolve hostname git.example.com"
    run = make(tpl, ["Start", f"[Tachyon] Fehler: {error}"], status=Run.Status.ERROR, error=error)
    (entry,) = entries(run)
    assert entry["n"] == 2 and entry["message"] == error and entry["hint"]
    html = page(client, run)
    assert 'role="alert">git' not in html and html.count("DNS-Auflösung fehlgeschlagen") == 1
    lost = make(tpl, ["Start"], status=Run.Status.ERROR, error="Worker verloren")
    assert entries(lost)[0]["n"] is None and "data-log-line" not in page(client, lost)


def test_ansible_errors_without_host(tpl):  # noqa: F811
    run = make(tpl, ["[WARNING]: x", "ERROR! the role 'web' was not found", "ERROR! the role 'web' was not found"])
    (entry,) = entries(run)
    assert entry["message"] == "the role 'web' was not found" and entry["n"] == 2


def test_only_lines_of_this_run(tpl):  # noqa: F811
    make(tpl, ["TASK [x] ***", fatal("a", msg="fremd")])
    assert failures(make(tpl, ["TASK [x] ***", "ok: [a]"])) is None


def test_query_count_does_not_grow(tpl):  # noqa: F811
    def count(tasks):
        lines = []
        for i in range(tasks):
            lines += [f"TASK [t{i}] ***", fatal("a", msg=f"m{i}"), "fatal: [b]: FAILED! => {", '    "msg": "x"', "}"]
        run = make(tpl, lines)
        with CaptureQueriesContext(
            connection,
        ) as ctx:
            assert failures(run)
        return len(ctx)

    assert count(2) == count(60) <= 3
