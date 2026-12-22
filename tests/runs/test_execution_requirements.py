"""Ende-zu-Ende: Job mit requirements.yml (lokale Collection), auch als erneuter Lauf"""

import subprocess
import sys

import pytest

from runs.models import Run
from runs.tasks import execute_run

PLAY = """
- hosts: all
  gather_facts: false
  tasks:
    - ansible.builtin.ping:
"""


@pytest.fixture
def collection(tmp_path):
    exe = str(__import__("pathlib").Path(sys.executable).with_name("ansible-galaxy"))
    subprocess.run(
        [exe, "collection", "init", "demo.tst", "--init-path", str(tmp_path / "src")], check=True, capture_output=True
    )
    subprocess.run(
        [exe, "collection", "build", str(tmp_path / "src/demo/tst"), "--output-path", str(tmp_path)],
        check=True,
        capture_output=True,
    )
    return tmp_path / "demo-tst-1.0.0.tar.gz"


@pytest.mark.django_db(transaction=True)
def test_job_with_requirements_and_rerun(local_template, collection, tmp_path, settings):
    settings.TACHYON_REQUIREMENTS_CACHE_DIR = str(tmp_path / "cache")
    t = local_template(
        PLAY, extra={"collections/requirements.yml": f"collections:\n  - name: {collection}\n    type: file\n"}
    )
    first = Run.objects.create(project=t.project, template=t, template_name=t.name, inventory=t.inventory, mode="run")
    assert execute_run(first.pk) == Run.Status.SUCCESS, list(first.lines.values_list("text", flat=True))
    from runs.service import start_run

    again = start_run(t, "run", None, rerun_of=first, full=True)
    status = execute_run(again.pk)
    again.refresh_from_db()
    assert status == Run.Status.SUCCESS, (again.error, list(again.lines.values_list("text", flat=True))[-5:])
    texts = list(again.lines.values_list("text", flat=True))
    # Zweiter Lauf: Collections aus dem geprüften Cache, keine neue Installation
    assert any("aus dem Cache" in t for t in texts), texts[:5]
