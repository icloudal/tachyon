import pytest
from django.contrib.auth import get_user_model

PW = "Sehr-sicheres-Passwort-42"


@pytest.fixture
def make_user(db):
    def _make(name, **kw):
        return get_user_model().objects.create_user(username=name, password=PW, **kw)

    return _make


@pytest.fixture
def project(make_user):
    from projects.models import Membership, Project, Role

    owner = make_user("owner")
    p = Project.objects.create(name="Web", slug="web", created_by=owner)
    Membership.objects.create(project=p, user=owner, role=Role.OWNER)
    return p


@pytest.fixture
def local_template(project, tmp_path, settings):
    """Vorlage mit echtem lokalem Git-Repository und einem Playbook gegen localhost"""
    import subprocess
    import sys

    from inventories.models import Inventory
    from playbooks.models import Template
    from repos.models import Repository

    def make(playbook: str, extra: dict | None = None):
        bare = tmp_path / "bare.git"
        work = tmp_path / "work"
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
        (work / "site.yml").write_text(playbook)
        for rel, text in (extra or {}).items():
            (work / rel).parent.mkdir(parents=True, exist_ok=True)
            (work / rel).write_text(text)
        subprocess.run(["git", "-C", str(work), "add", "."], check=True)
        subprocess.run(
            ["git", "-C", str(work), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"], check=True
        )
        subprocess.run(["git", "-C", str(work), "push", "-q", str(bare), "main"], check=True)
        settings.TACHYON_GIT_TEST_ALLOW_FILE = True
        repo = Repository.objects.create(project=project, name="lokal", url=bare.as_uri(), branch="main")
        inv = Inventory.objects.create(
            project=project,
            name="lokal",
            kind="static",
            fmt="ini",
            content=f"localhost ansible_connection=local ansible_python_interpreter={sys.executable}\n",
        )
        return Template.objects.create(
            project=project,
            name="Test",
            repository=repo,
            playbook="site.yml",
            inventory=inv,
            extra_vars=f"target: {tmp_path / 'out.txt'}\n",
            timeout_seconds=120,
        )

    return make
