"""The folder examples/: everything in it can be loaded and started as the guide says"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from django.contrib.auth import get_user_model

from credentials.models import Credential, CredentialType, Kind
from inventories.models import Inventory
from inventories.parse import parse_static
from playbooks import transfer
from playbooks.survey import parse_survey
from projects.models import Project
from repos.models import Repository

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"
PLAYBOOKS = sorted((EXAMPLES / "playbooks").glob("*.yml"))
ROWS = json.loads((EXAMPLES / "job-templates.json").read_text())["templates"]


@pytest.mark.django_db
def test_every_job_template_can_be_imported():
    get_user_model().objects.create_user("ana", password="x" * 14)
    p = Project.objects.create(name="demo", slug="demo")
    Repository.objects.create(project=p, name="Examples", url="https://git.example.com/tachyon.git")
    for name in ("This job", "Linux servers", "Windows servers"):
        Inventory.objects.create(project=p, name=name, kind="static", fmt="ini", content="web1\n")
    Credential.objects.create(project=p, name="SSH key", kind=Kind.SSH_KEY)
    windows = CredentialType.objects.get(name="Windows (WinRM)")
    Credential.objects.create(project=p, name="Windows account", kind=Kind.CUSTOM, credential_type=windows)
    items = transfer.check(p, transfer.parse((EXAMPLES / "job-templates.json").read_text()))
    assert [(i.name, i.errors, i.missing) for i in items if i.errors or i.missing] == []


def test_job_templates_and_playbooks_belong_together():
    assert {r["playbook"] for r in ROWS} == {p.relative_to(ROOT).as_posix() for p in PLAYBOOKS}
    for row in ROWS:
        parse_survey(row.get("survey_spec", ""))


def test_guide_names_every_playbook():
    guide = (EXAMPLES / "README.md").read_text()
    assert [p.name for p in PLAYBOOKS if f"playbooks/{p.name}" not in guide] == []
    assert [r["name"] for r in ROWS if r["name"] not in guide] == []


def test_inventory_without_a_server():
    tree = parse_static((EXAMPLES / "inventories/localhost.yml").read_text(), "yaml")
    assert tree.hosts == ["localhost"]


@pytest.mark.parametrize("playbook", [p for p in PLAYBOOKS if "windows" not in p.name], ids=lambda p: p.stem)
def test_syntax(playbook):
    command = Path(sys.executable).parent / "ansible-playbook"
    if not command.exists() and not shutil.which("ansible-playbook"):
        pytest.skip("ansible-core is not installed")
    inventory = EXAMPLES / "inventories/localhost.yml"
    done = subprocess.run(
        [command if command.exists() else "ansible-playbook", "-i", inventory, "--syntax-check", playbook],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("playbook", PLAYBOOKS, ids=lambda p: p.stem)
def test_playbook_explains_itself(playbook):
    text = playbook.read_text()
    assert text.startswith("---\n# "), "starts with a comment that says what it does"
    assert all(t.get("name") for play in yaml.safe_load(text) for t in [play, *play["tasks"]])
