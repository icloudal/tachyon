from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from projects.models import Project
from runs.models import Run

TOKEN = "m" * 40


@pytest.fixture
def data(db):
    u = get_user_model().objects.create_user(username="ana", password="x")
    p = Project.objects.create(name='Web "1"', slug="web", created_by=u)
    now = timezone.now()
    Run.objects.create(project=p, template_name="T", mode="run", status="running", started_at=now)
    Run.objects.create(project=p, template_name="T", mode="run", status="queued")
    Run.objects.create(
        project=p,
        template_name="T",
        mode="run",
        status="success",
        started_at=now - timedelta(seconds=30),
        finished_at=now,
    )
    Run.objects.create(
        project=p,
        template_name="T",
        mode="run",
        status="failed",
        started_at=now - timedelta(seconds=10),
        finished_at=now,
    )
    return p


def test_off_without_token(client, data, settings):
    settings.TACHYON_METRICS_TOKEN = ""
    assert client.get("/metrics").status_code == 404


def test_needs_token(client, data, settings):
    settings.TACHYON_METRICS_TOKEN = TOKEN
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", HTTP_AUTHORIZATION="Bearer falsch").status_code == 401


def test_exposition(client, data, settings):
    settings.TACHYON_METRICS_TOKEN = TOKEN
    r = client.get("/metrics", HTTP_AUTHORIZATION=f"Bearer {TOKEN}")
    assert r.status_code == 200
    assert r["Content-Type"].startswith("text/plain; version=0.0.4")
    body = r.content.decode()
    assert "# TYPE tachyon_jobs_running gauge" in body
    assert "tachyon_jobs_running 1" in body
    assert "tachyon_jobs_queued 1" in body
    assert 'tachyon_jobs_finished_total{project="web",status="success"} 1' in body
    assert 'tachyon_jobs_finished_total{project="web",status="failed"} 1' in body
    assert 'tachyon_job_duration_seconds_sum{project="web"} 40' in body
    assert 'tachyon_job_duration_seconds_count{project="web"} 2' in body
    assert "tachyon_info{version=" in body
    assert "tachyon_approvals_waiting 0" in body


def test_label_escaping():
    from tachyon.metrics import label

    assert label('a"b\\c\nd') == 'a\\"b\\\\c\\nd'
