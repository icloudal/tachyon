"""Container images: errors that would only be noticed in production"""

from pathlib import Path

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
