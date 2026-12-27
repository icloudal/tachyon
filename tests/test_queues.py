"""Jobs and short tasks have separate queues: a long job must not hold up schedules, notifications and alerts"""

from django.conf import settings

from tachyon.celery import app


def queue_of(name: str) -> str:
    return app.amqp.router.route({}, name)["queue"].name


def test_only_jobs_are_in_the_job_queue():
    app.loader.import_default_modules()
    own = [n for n in app.tasks if not n.startswith("celery.")]
    assert "tachyon.execute_run" in own and "notifications.run_finished" in own
    assert [n for n in own if queue_of(n) == settings.JOB_QUEUE] == ["tachyon.execute_run"]
    assert {queue_of(n) for n in own} == {settings.JOB_QUEUE, "tasks"}


def test_everything_on_the_clock_is_a_short_task():
    names = {e["task"] for e in settings.CELERY_BEAT_SCHEDULE.values()}
    assert {queue_of(n) for n in names} == {"tasks"}
