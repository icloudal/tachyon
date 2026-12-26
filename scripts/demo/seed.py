"""Sample data for the live demo: an invented company with about 3200 hosts and 58,000 jobs in half a year

    TACHYON_PASSWORD=... TACHYON_TOTP_SECRET=... python scripts/demo/seed.py

Only for an empty database. All names, addresses and keys are invented"""

import os
import random
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "tachyon.settings")

import django  # noqa: E402

django.setup()

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ed25519  # noqa: E402
from django.conf import settings  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.db import connection, transaction  # noqa: E402
from django.utils import timezone  # noqa: E402

from board.models import Card  # noqa: E402
from credentials.models import Credential, CredentialType, Kind  # noqa: E402
from dashboards.models import Alert, Dashboard  # noqa: E402
from dashboards.widgets import clean_widget  # noqa: E402
from environments.models import Environment  # noqa: E402
from hosts.models import rows_from_run  # noqa: E402
from inventories.models import Inventory  # noqa: E402
from mfa import service  # noqa: E402
from mfa.models import SecurityKey, TotpDevice  # noqa: E402
from notifications.models import Channel  # noqa: E402
from playbooks.models import Template  # noqa: E402
from projects.models import Membership, Project, Role  # noqa: E402
from repos.models import Repository  # noqa: E402
from repos.views import _snapshot_key  # noqa: E402
from runs.models import Run, RunLine  # noqa: E402
from schedules.cron import Cron  # noqa: E402
from schedules.models import Schedule  # noqa: E402
from webhooks.models import Webhook  # noqa: E402
from workflows.models import Step, StepRun, Workflow, WorkflowRun  # noqa: E402

DAYS = 180
rnd = random.Random(7)  # noqa: S311 - sample data, should look the same on every run
now = timezone.now()

SITES = ["zrh", "fra", "ams", "lon"]
# Project: short name, prefix of the hosts, number of hosts, job templates
PROJECTS = {
    "Infrastructure": ("infrastructure", "srv", 420, []),
    "Linux platform": ("linux", "lnx", 960, ["Patch Linux servers", "SSH hardening", "Base configuration",
                       "Renew certificates", "Log rotation", "NTP configuration"]),
    "Windows servers": ("windows", "win", 540, ["Windows updates", "IIS configuration", "Local administrators",
                        "Defender policies", "SQL Server patches"]),
    "Network": ("network", "net", 310, ["Backup switch configs", "Deploy ACLs", "Firewall rules", "VLAN rollout",
                "BGP check"]),
    "Databases": ("databases", "db", 180, ["PostgreSQL minor upgrade", "Restore test", "MariaDB configuration",
                  "Replication check"]),
    "Kubernetes": ("kubernetes", "k8s", 240, ["Node upgrade", "etcd backup", "Ingress rollout", "Node hardening"]),
    "Web services": ("web-services", "web", 350, ["Deploy web shop", "Rolling restart", "CDN purge",
                     "Nginx configuration"]),
    "Security baseline": ("security", "sec", 220, ["CIS audit", "Rotate credentials", "Vulnerability scan"]),
}  # fmt: skip
TASKS = ["Gathering Facts", "Check preconditions", "Install packages", "Write configuration",
         "Validate configuration", "Set permissions", "Enable service", "Check service state"]  # fmt: skip
CONFIG_TASK = 4


def make_users():
    U = get_user_model()
    demo = U.objects.create_superuser("demo", "demo@example.org", os.environ["TACHYON_PASSWORD"])
    demo.language = "en"
    demo.save()
    device = TotpDevice.objects.create(user=demo)
    device.set_pending(os.environ["TACHYON_TOTP_SECRET"])
    device.save()
    device.activate_pending()
    device.confirmed_at = now - timedelta(days=40)
    device.save()
    for i, (name, age, used) in enumerate([("YubiKey 5C NFC", 38, 0.2), ("YubiKey 5 Nano (backup)", 37, 21)]):
        key = SecurityKey.objects.create(user=demo, name=name, credential_id=f"demo-{i}", public_key=b"x", sign_count=3)
        SecurityKey.objects.filter(pk=key.pk).update(
            created_at=now - timedelta(days=age), last_used_at=now - timedelta(days=used)
        )
    service.new_recovery_codes(demo)
    others = []
    for name in ("ana.meier", "j.keller", "m.rossi", "s.dubois", "l.garcia"):
        user = U(username=name, email=f"{name}@example.org", last_login=now - timedelta(hours=rnd.uniform(1, 90)))
        user.set_unusable_password()
        user.save()
        others.append(user)
    return demo, others


def ssh_key() -> str:
    key = ed25519.Ed25519PrivateKey.generate()
    form = (serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption())
    return key.private_bytes(*form).decode()


def credential(project, name, kind, secret, **kw):
    c = Credential(project=project, name=name, kind=kind, **kw)
    c.set_secret(secret)
    c.save()
    return c


def fake_repository(repo) -> None:
    """Content of the repository: there is no Git server, so the state is put directly into the cache"""

    def tasks(tag):
        return f"- name: Example\n  ansible.builtin.debug:\n    msg: {tag}\n  tags: [{tag}]\n"

    def play(hosts, *roles):
        return f"---\n- name: Run\n  hosts: {hosts}\n  become: true\n  roles:\n" + "".join(
            f"    - {r}\n" for r in roles
        )

    files = {
        "README.md": "# Ansible\n",
        "ansible.cfg": "[defaults]\nroles_path = ./roles\nforks = 20\nhost_key_checking = False\n",
        "collections/requirements.yml": "collections:\n  - ansible.posix\n  - ansible.windows\n  - community.general\n",
        "inventories/linux/host_vars/web-01.yml": "\nntp: true\n",
        "inventories/production/group_vars/all.yml": "stage: prod\n",
        "inventories/production/group_vars/vault.yml": "$ANSIBLE_VAULT;1.1;AES256\n6331\n",
        "inventories/production/hosts.yml": "all: {}\n",
        "inventories/staging/hosts.yml": "all: {}\n",
        "playbooks/certificates.yml": play("web", "certificates"),
        "playbooks/maintenance/updates.yml": play("linux", "base", "updates"),
        "playbooks/security/fail2ban.yml": play("linux", "fail2ban"),
        "playbooks/security/firewall.yml": play("linux", "firewall"),
        "playbooks/tools/ping.yml": "- hosts: all\n  tasks:\n    - ansible.builtin.ping:\n",
        "roles/firewall/tasks/audit.yml": tasks("audit"),
    }
    for role in ("base", "certificates", "fail2ban", "firewall", "ssh_hardening", "updates"):
        files[f"roles/{role}/tasks/main.yml"] = tasks(role)
    commit = f"{rnd.getrandbits(160):040x}"
    sizes = [(path, len(text)) for path, text in sorted(files.items())]
    cache.set(_snapshot_key(repo), {"commit": commit, "files": sizes, "texts": files, "truncated": False}, None)


def lint_job():
    """A job of ansible-lint with a finding, as the newest in the list"""
    repo = Repository.objects.get(name="ansible-infra")
    commit = cache.get(_snapshot_key(repo))["commit"]
    finding = {
        "rule": "yaml[empty-lines]", "path": "inventories/linux/host_vars/web-01.yml", "line": 1, "level": "warning",
        "text": "Too many blank lines (1 > 0)", "url": "https://docs.ansible.com/projects/lint/rules/yaml/",
    }  # fmt: skip
    run = Run.objects.create(
        project=repo.project, template_name=f"ansible-lint: {repo.name}", mode="check", adhoc={"lint": repo.pk},
        status="success", launched=True, created_by=repo.project.created_by, commit=commit, line_count=1,
        started_at=now - timedelta(minutes=2), finished_at=now - timedelta(minutes=1, seconds=48), exit_code=0,
        created_at=now - timedelta(minutes=2),
    )  # fmt: skip
    RunLine.objects.create(run=run, n=1, text=f"{finding['path']}:1: {finding['rule']}: {finding['text']}")
    repo.lint_result = {"commit": commit, "at": now.isoformat(), "run": run.pk, "total": 1, "items": [finding]}
    repo.save()


def make_projects(demo, others):
    """Projects with repository, inventory and job templates; returns templates and hosts per project"""
    templates, hosts = [], {}
    for name, (slug, prefix, count, names) in PROJECTS.items():
        p = Project.objects.create(name=name, slug=slug, created_by=demo)
        Membership.objects.create(project=p, user=demo, role=Role.OWNER)
        for user in rnd.sample(others, 3):
            Membership.objects.create(project=p, user=user, role=rnd.choice([Role.RUNNER, Role.GUEST]))
        hosts[p.pk] = [f"{SITES[i % 4]}-{prefix}-{i // 4 + 1:03d}" for i in range(count)]
        content = "\n".join(f"[{s}]\n" + "\n".join(h for h in hosts[p.pk] if h.startswith(s)) for s in SITES) + "\n"
        if not names:
            templates += infrastructure(p, demo, hosts)
            continue
        url = f"https://gitlab.example.org/ops/ansible-{slug}.git"
        repo = Repository.objects.create(project=p, name=f"ansible-{slug}", url=url, branch="main")
        inv = Inventory.objects.create(
            project=p,
            name="Production",
            kind="static",
            fmt="ini",
            content=content,
            host_count=count,
            host_names=hosts[p.pk],
        )
        for t in names:
            playbook = f"playbooks/{t.lower().replace(' ', '-')}.yml"
            templates.append(
                Template.objects.create(
                    project=p, name=t, repository=repo, inventory=inv, playbook=playbook, forks=50, created_by=demo
                )
            )
    return templates, hosts


def infrastructure(p, demo, hosts):
    """The project in which the demo shows everything: credentials, environments, workflow, schedules, channels,
    webhooks"""
    p.description = "All servers and the network: updates, users, firewall, monitoring and backups"
    p.save()
    token = credential(p, "gitlab-deploy-token", Kind.TOKEN, "x" * 24, description="Read access to ansible-infra")
    key = credential(p, "ansible-ssh", Kind.SSH_KEY, ssh_key(), username="ansible", description="All Linux servers")
    credential(p, "ssh_dmz", Kind.SSH_KEY, ssh_key(), username="ansible", description="Servers in the DMZ")
    credential(p, "ssh_storage", Kind.SSH_KEY, ssh_key(), username="storage", description="Storage systems")
    vault = credential(p, "vault-infra", Kind.VAULT_PASSWORD, "v" * 20)
    url = "https://gitlab.example.org/ops/ansible-infra.git"
    repo = Repository.objects.create(
        project=p, name="ansible-infra", url=url, branch="main", credential=token, description="Playbooks and roles"
    )
    groups = {"web": 64, "db": 24, "proxy": 8, "app": 96, "cache": 12, "queue": 9, "monitoring": 6, "storage": 18}
    names = {g: [f"{g}-{i:02d}" for i in range(1, n + 1)] for g, n in groups.items()}
    hosts[p.pk] = [h for hs in names.values() for h in hs]
    inv = Inventory.objects.create(
        project=p, name="Production", kind="static", fmt="ini", description="Data center A",
        content="\n".join(f"[{g}]\n" + "\n".join(hs) + "\n" for g, hs in names.items()), host_count=len(hosts[p.pk]),
        host_names=hosts[p.pk],
    )  # fmt: skip
    Inventory.objects.create(
        project=p,
        name="Staging",
        kind="static",
        fmt="ini",
        content="[web]\nstg-web-01\n",
        host_count=1,
        host_names=["stg-web-01"],
    )
    prod = Environment.objects.create(
        project=p, name="Production", description="Proxy and NTP for the data center",
        variables="stage: prod\nntp_servers: [ntp1.example.org, ntp2.example.org]\n",
        env_vars="HTTPS_PROXY=http://proxy.example.org:3128\n",
    )  # fmt: skip
    Environment.objects.create(project=p, name="Staging", variables="stage: staging\n")
    made = {}
    for name, kw in {
        "Install patches": {"playbook": "playbooks/maintenance/updates.yml", "become": True, "labels": "linux",
                            "description": "Security updates, reboot only if needed"},
        "Renew certificates": {"playbook": "playbooks/certificates.yml", "limit": "web:proxy",
                               "description": "Let's Encrypt certificates of the web servers"},
        "Firewall audit": {"kind": "role", "role_path": "roles/firewall", "role_tasks": "audit", "tags": "audit",
                           "labels": "security", "description": "Compares the rules with the desired state"},
        "Configure firewall": {"kind": "role", "role_path": "roles/firewall", "role_tasks": "main", "become": True,
                               "labels": "security"},
        "Create users": {"playbook": "playbooks/maintenance/updates.yml", "become": True},
    }.items():  # fmt: skip
        made[name] = Template.objects.create(
            project=p, name=name, repository=repo, inventory=inv, ssh_credential=key, vault_credential=vault,
            environment=prod, created_by=demo, **kw,
        )  # fmt: skip
    fake_repository(repo)
    Credential.objects.filter(project=p).update(created_by=demo)
    for name, cron, mode in (
        ("Configure firewall", "0 3 * * 1-5", "check"), ("Create users", "30 2 * * *", "check"),
        ("Firewall audit", "0 22 * * 0", "run"),
    ):  # fmt: skip
        Schedule.objects.create(
            project=p,
            template=made[name],
            cron=cron,
            mode=mode,
            created_by=demo,
            next_run_at=Cron.parse(cron).next_after(timezone.localtime(now)),
        )
    ops = Channel(project=p, name="Ops channel", kind="teams", language="en", last_sent_at=now - timedelta(hours=5))
    ops.set_url("https://prod.westeurope.logic.azure.com/workflows/demo")
    ops.save()
    Channel.objects.create(
        project=p, name="On-call e-mail", kind="email", recipients="oncall@example.org, lead@example.org", language="en"
    )
    flow = Workflow.objects.create(project=p, name="Monthly patch day", description="Check, approval, apply")
    patch = made["Install patches"]
    Step.objects.create(workflow=flow, position=1, kind="template", template=patch, mode="check")
    Step.objects.create(
        workflow=flow, position=2, kind="approval", prompt="Roll out patches to production?", timeout_hours=8
    )
    Step.objects.create(workflow=flow, position=3, kind="template", template=patch, mode="run")
    CredentialType.objects.create(
        name="Fortinet API", description="FortiGate REST API",
        fields_yaml="- id: url\n  label: API URL\n- id: token\n  label: API token\n  secret: true",
        injectors_yaml='env:\n  FORTI_TOKEN: "{{ token }}"\nextra_vars:\n  forti_url: "{{ url }}"',
        fields=[
            {"id": "url", "help": "", "label": "API URL", "secret": False, "required": True},
            {"id": "token", "help": "", "label": "API token", "secret": True, "required": True},
        ],
        injectors={"env": {"FORTI_TOKEN": "{{ token }}"}, "extra_vars": {"forti_url": "{{ url }}"}},
    )  # fmt: skip
    common = {"project": p, "enabled": True, "secret_hash": "0" * 64}
    Webhook.objects.create(name="GitLab main", kind="gitlab", template=patch, mode="check", branch="main", **common)
    Webhook.objects.create(
        name="Azure DevOps release", kind="azure_devops", workflow=flow, mode="run", branch="release", **common
    )
    alert = {"project": p, "checked_at": now, "changed_at": now - timedelta(hours=4)}
    Alert.objects.create(name="Slow patches", metric="avg", threshold=30, template="patch", value=240, **alert)
    Alert.objects.create(
        name="Success rate too low", metric="rate", direction="below", threshold=99, hours=168, value=97,
        state="firing", **alert,
    )  # fmt: skip
    return list(made.values())


def host_stats(status, hosts):
    stats = {}
    for i, h in enumerate(hosts):
        bad = status == "failed" and (i == 0 or rnd.random() < 0.06)
        lost = bad and rnd.random() < 0.25
        stats[h] = {
            "ok": rnd.randint(8, 40), "changed": rnd.choice([0, 0, 0, 1, 3]), "failed": int(bad and not lost),
            "unreachable": int(lost), "skipped": rnd.randint(0, 6), "rescued": 0, "ignored": 0,
        }  # fmt: skip
    return stats


def make_runs(templates, hosts, users):
    """Half a year of jobs: schedules at night, people during the day, less on weekends, plus a few bad days"""
    profile = {
        t.pk: (
            rnd.choice([1, 2, 3, 5, 8]), rnd.uniform(40, 700), rnd.choice([0.001, 0.002, 0.004, 0.008, 0.025]),
            rnd.random() < 0.3,
        )
        for t in templates
    }  # fmt: skip
    weak = {pk: rnd.sample(hs, 5) for pk, hs in hosts.items()}
    weights = [profile[t.pk][0] for t in templates]
    runs = []
    for d in range(DAYS, -1, -1):
        day = timezone.localtime(now - timedelta(days=d))
        bad_day = d in (17, 58, 101)
        n = int((250 + (DAYS - d) * 1.5) * (0.45 if day.weekday() >= 5 else 1) * rnd.uniform(0.9, 1.1))
        for t in rnd.choices(templates, weights=weights, k=n):
            night = rnd.random() < 0.45
            hour = int(rnd.triangular(0, 6, 2)) if night else min(23, max(0, int(rnd.gauss(13, 3.6))))
            at = day.replace(hour=hour, minute=rnd.randrange(60), second=rnd.randrange(60))
            _w, mean, error, audits = profile[t.pk]
            seconds = max(6, rnd.gauss(mean * (1 + 0.0006 * (d - 90)), mean * 0.15))
            end = at + timedelta(seconds=seconds)
            x = rnd.random() / (14 if bad_day and t.project.slug in ("network", "web-services") else 1)
            y = rnd.random()
            status = "failed" if x < error else "error" if y < 0.002 else "canceled" if y < 0.007 else "success"
            # A month ago a few hosts per job are enough, otherwise the database gets unnecessarily large
            pool = rnd.sample(hosts[t.project_id], rnd.choice([6, 12, 24, 40]) if d < 31 else 3)
            if status == "failed" and rnd.random() < 0.7:
                pool = list(dict.fromkeys(rnd.choices(weak[t.project_id], weights=[8, 5, 3, 2, 1]) + pool))
            person = None if night else rnd.choice(users)
            if end >= now:
                continue
            runs.append(
                Run(
                    project=t.project, template=t, template_name=t.name, inventory_name="Production",
                    environment_name=t.environment.name if t.environment_id else "", created_by=person,
                    mode="check" if rnd.random() < (0.7 if audits else 0.2) else "run", status=status,
                    commit=f"{rnd.getrandbits(160):040x}", created_at=at, started_at=at, finished_at=end,
                    exit_code=0 if status == "success" else 2, stats=host_stats(status, pool),
                )
            )  # fmt: skip
    # Numbers in the order of the start time, as in real operation
    runs.sort(key=lambda r: r.created_at)
    Run.objects.bulk_create(runs, batch_size=2000)
    fields = ("run_id", "project_id", "host", "state", "mode", "ok", "changed", "failed", "unreachable", "skipped",
              "finished_at")  # fmt: skip
    # Column names are fixed values from above
    with connection.cursor() as cur, cur.copy(f"COPY hosts_hostresult ({', '.join(fields)}) FROM STDIN") as copy:
        for r in runs:
            for row in rows_from_run(r):
                copy.write_row([getattr(row, f) for f in fields])
    return runs


def output(run):
    """Output of a job with the start time of the tasks, matching the numbers per host"""
    hosts, stats = sorted(run.stats), run.stats
    playbook = run.template.playbook or run.template.role_path
    lines = [f"[Tachyon] Job #{run.pk}: {playbook} on Production", f"[Tachyon] Commit {run.commit[:8]}", ""]
    lines += [f"PLAY [{run.template_name}] ".ljust(80, "*"), ""]
    clock = run.started_at.timestamp()
    pause = (run.finished_at - run.started_at).total_seconds() / (len(TASKS) + 1)
    marks, gone = [[1, clock]], set()
    changes = {h: stats[h]["changed"] for h in hosts}
    for k, task in enumerate(TASKS):
        clock += pause
        marks.append([len(lines) + 1, round(clock, 1)])
        lines.append(f"TASK [{task}] ".ljust(80, "*"))
        for h in hosts:
            if h in gone:
                continue
            if k == 0 and stats[h]["unreachable"]:
                text = f"Failed to connect to the host via ssh: connect to host {h} port 22: Connection timed out"
                lines.append(
                    f'fatal: [{h}]: UNREACHABLE! => {{"changed": false, "msg": "{text}", "unreachable": true}}'
                )
                gone.add(h)
            elif k == CONFIG_TASK and stats[h]["failed"]:
                text = "/etc/app/main.conf:27: unknown directive 'max_conections'"
                lines.append(f'fatal: [{h}]: FAILED! => {{"changed": false, "msg": "{text}", "rc": 1}}')
                gone.add(h)
            elif changes[h] and k in (2, 3, 5):
                lines.append(f"changed: [{h}]")
                changes[h] -= 1
            else:
                lines.append(f"ok: [{h}]")
        lines.append("")
    lines.append("PLAY RECAP ".ljust(80, "*"))
    keys = ("ok", "changed", "unreachable", "failed", "skipped")
    lines += [f"{h:<26} : " + " ".join(f"{k}={stats[h][k]}" for k in keys) for h in hosts]
    return lines, marks


def add_outputs(templates, runs):
    """Output only for the newest jobs of every template, the older ones would be "cleaned up" """
    todo = []
    for t in templates:
        for status, n in (("success", 9), ("failed", 4)):
            todo += [r for r in reversed(runs) if r.template_id == t.pk and r.status == status][:n]
    lines = []
    for r in todo:
        text, r.timeline = output(r)
        r.line_count = len(text)
        lines += [RunLine(run=r, n=i, text=x) for i, x in enumerate(text, 1)]
    RunLine.objects.bulk_create(lines, batch_size=5000)
    Run.objects.bulk_update(todo, ["line_count", "timeline"], batch_size=500)
    shown = {r.pk for r in todo}
    Run.objects.exclude(pk__in=shown).filter(template__isnull=False).update(output_deleted=True)


def link_runs(runs):
    """Schedule and workflow point to real jobs"""
    for s in Schedule.objects.all():
        last = next((r for r in reversed(runs) if r.template_id == s.template_id and r.mode == s.mode), None)
        Schedule.objects.filter(pk=s.pk).update(last_run=last)
    flow = Workflow.objects.get()
    first = next(r for r in reversed(runs) if r.template_name == "Install patches" and r.status == "success")
    wrun = WorkflowRun.objects.create(
        project=flow.project, workflow=flow, workflow_name=flow.name, status="waiting", created_by=first.created_by
    )
    for step in flow.steps.order_by("position"):
        times = {1: (first.started_at, first.finished_at), 2: (first.finished_at, None)}.get(
            step.position, (None, None)
        )
        StepRun.objects.create(
            wrun=wrun, position=step.position, kind=step.kind, name=step.prompt or step.template.name,
            template=step.template, mode=step.mode, on_failure=step.on_failure, run_when=step.run_when,
            timeout_hours=step.timeout_hours, status={1: "success", 2: "waiting"}.get(step.position, "pending"),
            run=first if step.position == 1 else None, started_at=times[0], finished_at=times[1],
        )  # fmt: skip


def make_dashboards(demo, colleague):
    # Sizes in twelfths of the width
    def chart(title, w, h, **opts):
        return clean_widget({"type": "chart", "w": 2 * w, "h": 2 * h, "title": title, "opts": opts})

    def widget(kind, w, h, **kw):
        return clean_widget({"type": kind, "w": 2 * w, "h": 2 * h, **kw})

    numbers = [
        chart("Jobs", 3, 3, visual="number", metric="jobs"),
        chart("Failed jobs", 3, 3, visual="number", metric="failed"),
        chart("Average duration", 3, 3, visual="number", metric="avg"),
        chart("Success rate", 3, 3, visual="gauge", metric="rate", warn=90, crit=80),
    ]
    status = chart("Jobs by status", 8, 5, visual="bars", metric="jobs", group="status")
    history = chart("Status history per job template", 8, 6, visual="timeline", metric="jobs", group="template", top=10)
    heat = chart("When jobs run", 8, 5, visual="heatmap", metric="jobs")
    modes = chart("Check mode and Apply", 4, 5, visual="donut", metric="jobs", group="mode")
    per_project = chart("Jobs per project", 4, 6, visual="ranking", metric="jobs", group="project", top=8)
    errors = chart("Errors per job template", 4, 5, visual="ranking", metric="failed", group="template", top=8)
    schedules = widget("schedules", 4, 5)
    main = Project.objects.get(slug="infrastructure")

    def size(w, h, part):
        return {**part, "w": 2 * w, "h": 2 * h}

    jobs, failed, duration, rate = numbers
    by_template = chart("Duration per job template", 8, 6, visual="line", metric="avg", group="template", top=4)
    waiting = chart("Waiting time", 4, 4, visual="number", metric="wait")
    changes = chart("Changed hosts", 8, 5, visual="bars", metric="changed")
    changed_hosts = chart("Most changed hosts", 4, 5, visual="ranking", metric="changed", group="host", top=8)
    people = chart("Apply per person", 4, 5, visual="ranking", metric="jobs", group="user", mode="run", top=8)
    layers = chart("Jobs per project", 8, 5, visual="area", metric="jobs", group="project", top=5)
    stacked = chart("Jobs per template", 8, 5, visual="area", metric="jobs", group="template", top=5)
    table = chart("Key figures per job template", 8, 6, visual="table", metric="jobs", group="template", top=10)

    def add(user, name, layout, **kw):
        Dashboard.objects.create(user=user, name=name, layout=layout, period="30", **kw)

    add(demo, "Operations", [*numbers, status, widget("hosts", 4, 5), history, per_project, heat, schedules],
        share_project=main)  # fmt: skip
    add(demo, "Failures", [size(4, 4, failed), size(4, 4, rate), size(4, 4, modes),
                           size(8, 5, history), errors, size(12, 5, widget("hosts", 12, 5))])  # fmt: skip
    add(demo, "Security", [widget("drift", 8, 5), size(4, 5, rate), changes, changed_hosts, people, layers])
    add(colleague, "Patch day", [size(8, 7, by_template), size(4, 4, jobs), widget("running", 4, 3),
                                 size(4, 5, failed), size(8, 5, status), table, size(4, 6, changed_hosts)],
        share_project=main)  # fmt: skip
    # Every project with its own layout
    boards = {
        "linux": ("Linux", [*numbers, status, widget("hosts", 4, 5), history, widget("fix", 4, 6), heat, modes]),
        "windows": ("Windows", [size(4, 7, modes), size(8, 7, status), size(3, 4, jobs), size(3, 4, failed),
                                size(6, 4, widget("running", 6, 4)), size(8, 6, table), size(4, 6, errors)]),
        "network": ("Network", [size(8, 8, by_template), size(4, 4, duration), waiting, changes, changed_hosts,
                                size(12, 5, history)]),
        "databases": ("Databases", [size(4, 5, rate), size(8, 5, heat), stacked, size(4, 5, errors),
                                    size(4, 6, widget("fix", 4, 6)), history]),
    }  # fmt: skip
    for slug, (name, parts) in boards.items():
        pk = Project.objects.get(slug=slug).pk
        add(demo, name, [{**w, "project": pk} for w in parts], color={"windows": "3", "databases": "8"}.get(slug, "1"))


def make_patches(runs):
    """Update state: most hosts current, some outdated, with a pending restart or failed"""
    from hosts.models import HostPatch

    rows = {}
    for run in runs:
        if "patch" in run.template_name.lower() and run.mode == "run" and run.status in ("success", "failed"):
            for host, s in run.stats.items():
                rows[run.project_id, host] = HostPatch(
                    project_id=run.project_id, host=host, patched_at=run.finished_at,
                    count=rnd.choice([0, 0, 2, 5, 11]), failed=bool(s["failed"]), reboot=rnd.random() < 0.06, run=run,
                )  # fmt: skip
    HostPatch.objects.bulk_create(rows.values(), batch_size=2000)


def make_cards(project, templates, people):
    """Kanban board with sample cards. In the checklist "*" means done"""
    rows = [
        ("ideas", "Rotate SSH keys every quarter", "", 3, None, None, None, "security", []),
        ("ideas", "Show certificate expiry on the wall screen", "Two nearly expired last month", 2, None, None, None,
         "monitoring", []),
        ("ideas", "Replace the old NTP role", "", 2, None, None, None, "linux, cleanup", []),
        ("todo", "Test the restore of the database backup", "Compare the row counts afterwards", 1, 0, 3, None,
         "database", ["Restore to a second server", "Compare row counts", "Write down the duration"]),
        ("todo", "Move firewall exceptions to group_vars", "", 2, 1, None, "Configure firewall", "security, linux", []),
        ("doing", "Patch the web servers without downtime", "One server at a time", 1, 0, -1,
         "Rolling web update", "linux",
         ["*Take the server out of the load balancer", "*Patch and reboot", "Check the health page", "Put it back"]),
        ("doing", "Document the on-call runbook", "", 2, 1, 6, None, "docs", ["*Contacts", "Escalation"]),
        ("done", "Firewall audit runs every night", "", 2, 0, None, "Firewall audit", "security", []),
        ("done", "ansible-lint without findings", "", 2, 1, None, None, "cleanup", []),
    ]  # fmt: skip
    for column, title, text, priority, who, due, template, labels, steps in rows:
        card = Card(
            project=project, title=title, text=text, column=column, priority=priority, created_by=people[0],
            assignee=None if who is None else people[who], labels=labels,
            due=None if due is None else timezone.localdate() + timedelta(days=due),
            template=next((t for t in templates if t.name == template), None),
            steps=[{"text": s.lstrip("*"), "done": s.startswith("*")} for s in steps],
            moved_at=timezone.now() - timedelta(days=3 if column == "doing" else 0),
        )  # fmt: skip
        card.place(column)
        card.save()
        if steps:
            text = "web-02 is done, no errors." if column == "doing" else "I can help on Thursday."
            card.comments.create(author=people[1], text=text)


def main() -> None:
    if settings.TACHYON_ENV == "prod":
        sys.exit("Sample data never in production")
    if get_user_model().objects.exists():
        sys.exit("The database is not empty")
    if not settings.TACHYON_REDIS_URL:
        sys.exit("TACHYON_REDIS_URL is missing: the server reads the content of the sample repository from there")
    # Set start times in the past
    Run._meta.get_field("created_at").auto_now_add = False
    demo, others = make_users()
    templates, hosts = make_projects(demo, others)
    runs = make_runs(templates, hosts, [demo, *others])
    add_outputs(templates, runs)
    link_runs(runs)
    make_patches(runs)
    lint_job()
    make_dashboards(demo, others[0])
    infra = Project.objects.get(slug="infrastructure")
    with transaction.atomic():
        make_cards(infra, templates, [demo, others[0]])
    with connection.cursor() as cur:
        cur.execute("ANALYZE")
    print(f"{len(runs)} Jobs, {sum(map(len, hosts.values()))} Hosts, {len(templates)} Job-Templates")


if __name__ == "__main__":
    main()
