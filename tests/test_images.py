"""Container images: errors that would only be noticed in production"""

import re
from pathlib import Path

import yaml

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"


def test_static_files_are_collected_like_in_production():
    """staticfiles.json is only created with TACHYON_ENV=prod. Without this file neither the web server nor the
    migration starts"""
    text = (DEPLOY / "Dockerfile").read_text(encoding="utf-8")
    step = text[text.index("RUN export") : text.index("USER 10001")]
    assert "TACHYON_ENV=prod" in step and "collectstatic" in step and "manage.py check" in step


def test_runner_has_its_own_git_lfs():
    text = (DEPLOY / "Dockerfile.runner").read_text(encoding="utf-8")
    assert "COPY --from=lfs" in text and "git git-lfs" not in text


def test_runner_collections_have_a_pinned_fallback():
    """Galaxy can be down: then the same collections come from Git, always at a fixed commit"""
    text = (DEPLOY / "Dockerfile.runner").read_text(encoding="utf-8")
    galaxy, git = (
        yaml.safe_load((DEPLOY / name).read_text(encoding="utf-8"))["collections"]
        for name in ("runner-collections.yml", "runner-collections-git.yml")
    )
    assert text.index("-r /tmp/runner-collections.yml") < text.index("-r /tmp/runner-collections-git.yml")
    repositories = {"azure.azcollection": "azure"}
    expected = [f"https://github.com/ansible-collections/{repositories.get(c['name'], c['name'])}.git" for c in galaxy]
    assert [c["name"] for c in git] == expected
    assert all(c["type"] == "git" and re.fullmatch(r"[0-9a-f]{40}", c["version"]) for c in git)
