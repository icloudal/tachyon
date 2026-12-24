"""Card "What went wrong" on the job page"""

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
            "TASK [nginx : Check [new]] ******",
            fatal("a", msg="broken", cmd="secret-roh"),
            "ok: [x]",
            fatal("b -> c", msg="broken"),
            fatal("d", msg="different"),
            "RUNNING HANDLER [Restart] ****",
            fatal("e", msg="broken"),
        ],
    )
    first, second = entries(run)
    assert first["message"] == "broken" and first["hosts"] == ["a", "b", "e"]
    assert first["tasks"] == ["nginx : Check [new]", "Restart"] and (first["n"], first["last"]) == (2, 7)
    assert second["message"] == "different" and second["n"] == 5


def test_ignored_errors_are_left_out(tpl):  # noqa: F811
    run = make(
        tpl,
        [
            "TASK [Single] ***",
            fatal("a", msg="whatever"),
            "...ignoring",
            fatal("b", msg="real"),
            # Loop: entries of the hosts mixed, "...ignoring" applies to all entries of a
            "TASK [Loop] ***",
            'failed: [a] (item=1) => {"msg": "a one"}',
            'failed: [c] (item=1) => {"msg": "c one"}',
            'failed: [a] (item=2) => {"msg": "a two"}',
            "...ignoring",
            fatal("c", msg="One or more items failed"),
        ],
    )
    assert [(e["message"], e["hosts"]) for e in entries(run)] == [("real", ["b"]), ("c one", ["c"])]


def test_only_ignored_errors_show_no_card(tpl, client, runner_user):  # noqa: F811
    run = make(tpl, ["TASK [x] ***", "[ERROR]: Task failed: whatever", fatal("a", msg="whatever"), "...ignoring"])
    assert failures(run) is None
    assert CARD not in page(client, run)


def test_rescued_errors_are_left_out(tpl):  # noqa: F811
    lines = ["TASK [One] ***", fatal("a", msg="rescued"), fatal("b", msg="rescued")]
    lines += ["TASK [Two] ***", fatal("a", msg="real")]
    stats = {"a": {"rescued": 1, "failed": 1}, "b": {"rescued": 1, "failed": 0}}
    assert [(e["message"], e["hosts"]) for e in entries(make(tpl, lines, stats=stats))] == [("real", ["a"])]


def test_unreachable_grouped_despite_addresses_and_hint_once(tpl, client, runner_user):  # noqa: F811
    msg = "Failed to connect to the host via ssh: ssh: connect to host {} port 22: Connection timed out"
    lines = ["TASK [Gathering Facts] ***"]
    lines += [fatal(f"web{i}", "UNREACHABLE", msg=msg.format(f"10.0.0.{i}"), unreachable=True) for i in range(1, 4)]
    run = make(tpl, lines)
    (entry,) = entries(run)
    assert entry["hosts"] == ["web1", "web2", "web3"] and entry["message"] == msg.format("10.0.0.1")
    html = page(client, run)
    assert html.count("Connection timed out: check ansible_host") == 1 and "hint-card" not in html


def test_stderr_instead_of_generic_message(tpl):  # noqa: F811
    lines = ["TASK [a] ***", fatal("x", msg="non-zero return code", rc=1, stderr="nginx: [emerg] Error", stdout="s")]
    lines += ["TASK [b] ***", fatal("y", msg="non-zero return code", stderr="", stdout="")]
    lines += ["TASK [c] ***", fatal("z", msg="non-zero return code", stderr="", stdout="")]
    lines += ["TASK [d] ***", fatal("z", censored="hidden due to no_log")]
    trace = "Traceback (most recent call last):\n  File x\nValueError: Cause"
    lines += ["TASK [e] ***", fatal("z", msg="MODULE FAILURE: See stdout/stderr", module_stderr=trace)]
    *messages, cause = [e["message"] for e in entries(make(tpl, lines))]
    assert cause.startswith("ValueError: Cause\nTraceback")
    assert messages == ["nginx: [emerg] Error"] + ["non-zero return code"] * 2 + ["hidden due to no_log"]


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ('{"changed": false, "msg": "Line 1\\nwith \\"Quote\\" and cut o', 'Line 1\nwith "Quote" and cut o'),
        ('{"msg": "cut off at the escape\\u00', "cut off at the escape"),
        ('{"msg": "am Backslash\\', "am Backslash"),
        ('{"changed": false, broken, "stderr": "only stderr"}', "only stderr"),
        ('{"msg": ["one", "two"]}', "one\ntwo"),
        ('{"msg": "colorful \\u001b[31mred\\u001b[0m\\u0000"}', "colorful red"),
        ('{"cmd": "without message', ""),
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
        assert "No readable message" in page(client, run)


def test_multiline_results_vvv_yaml_and_adhoc(tpl):  # noqa: F811
    vvv = ["TASK [x] ***", "fatal: [a]: FAILED! => {", '    "changed": false,', '    "msg": "from vvv"', "}"]
    vvv += ["ok: [b] => {", '    "msg": "does not belong here"', "}"]
    assert [e["message"] for e in entries(make(tpl, vvv))] == ["from vvv"]
    yml = [
        "TASK [x] ***",
        "fatal: [a]: FAILED! => ",
        "    changed: false",
        "    msg: |-",
        "        one",
        "        two",
    ]
    assert [e["message"] for e in entries(make(tpl, yml))] == ["one\ntwo"]
    adhoc = ["a | UNREACHABLE! => {", '    "msg": "gone"', "}", "b | FAILED | rc=1 >>", "Output", "c | SUCCESS => {"]
    found = entries(make(tpl, adhoc, adhoc={"module": "command"}))
    assert [(e["message"], e["hosts"], e["tasks"]) for e in found] == [
        ("gone", ["a"], ["command"]),
        ("Output", ["b"], ["command"]),
    ]


def test_output_is_escaped_and_masks_stay(tpl, client, runner_user):  # noqa: F811
    evil = "<script>alert(1)</script>"
    lines = [f"TASK [{evil}] ***", fatal('"><img src=x>', msg=f"{evil} token=***")]
    run = make(tpl, lines)
    for html in (page(client, run), page(client, run, "status")):
        assert CARD in html and "&lt;script&gt;alert(1)&lt;/script&gt; token=***" in html
        assert "<script>alert" not in html and "<img src=x" not in html


def test_limits_hosts_groups_and_length(tpl, client, runner_user):  # noqa: F811
    lines = ["TASK [x] ***"] + [fatal(f"h{i}", msg="same") for i in range(8)]
    lines += [fatal("z", msg=f"Message {i}") for i in range(6)] + [fatal("z", msg="x" * 6000)]
    lines[10] = fatal("z", msg="y" * 6000)
    run = make(tpl, lines)
    result = failures(run)
    assert len(result["entries"]) == 5 and result["more"] == 3
    first = result["entries"][0]
    assert first["hosts"] == ["h0", "h1", "h2", "h3", "h4"] and first["more_hosts"] == 3
    assert max(len(e["message"]) for e in result["entries"]) == MAX_MESSAGE + 2
    html = page(client, run)
    assert "<b>+3</b>" in html and "3 more error messages" in html


@pytest.mark.parametrize("status", ["success", "canceled", "running"])
def test_no_card_unless_failed(tpl, client, runner_user, status):  # noqa: F811
    run = make(tpl, ["TASK [x] ***", fatal("a", msg="Connection timed out")], status=status)
    assert failures(run) is None
    html = page(client, run)
    assert CARD not in html and 'id="run-failures"' in html
    # Canceled jobs keep the previous diagnosis
    assert ("hint-card" in html) == (status == "canceled")


def test_status_endpoint_delivers_card_out_of_band(tpl, client, runner_user):  # noqa: F811
    run = make(tpl, ["TASK [x] ***", fatal("a", msg="broken")], status=Run.Status.RUNNING)
    assert CARD not in page(client, run, "status")
    Run.objects.filter(pk=run.pk).update(status=Run.Status.FAILED)
    html = page(client, run, "status")
    assert '<div id="run-failures" hx-swap-oob="true"><section class="card fail-card">' in html
    assert 'data-log-line="2"' in html


def test_runner_error_shown_once_with_line_and_hint(tpl, client, runner_user):  # noqa: F811
    error = "git: ssh: Could not resolve hostname git.example.com"
    run = make(tpl, ["Start", f"[Tachyon] Error: {error}"], status=Run.Status.ERROR, error=error)
    (entry,) = entries(run)
    assert entry["n"] == 2 and entry["message"] == error and entry["hint"]
    html = page(client, run)
    assert 'role="alert">git' not in html and html.count("DNS resolution failed") == 1
    lost = make(tpl, ["Start"], status=Run.Status.ERROR, error="worker lost")
    assert entries(lost)[0]["n"] is None and "data-log-line" not in page(client, lost)


def test_ansible_errors_without_host(tpl):  # noqa: F811
    run = make(tpl, ["[WARNING]: x", "ERROR! the role 'web' was not found", "ERROR! the role 'web' was not found"])
    (entry,) = entries(run)
    assert entry["message"] == "the role 'web' was not found" and entry["n"] == 2


def test_only_lines_of_this_run(tpl):  # noqa: F811
    make(tpl, ["TASK [x] ***", fatal("a", msg="foreign")])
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
