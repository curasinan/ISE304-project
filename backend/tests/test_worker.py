import pytest
from celery.exceptions import Retry
from sqlalchemy.exc import OperationalError

from app import job_queue


@pytest.fixture
def worker(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    from app import worker

    return worker


def test_a_failed_attempt_is_repeated_later(worker, monkeypatch):
    waits = []

    def retry(countdown):
        waits.append(countdown)
        return Retry()

    monkeypatch.setattr(worker.import_match, "retry", retry)
    monkeypatch.setattr(worker, "run_attempt", lambda _engine, job_id: job_id == "bad")
    worker.import_match.run("good")
    assert waits == []
    with pytest.raises(Retry):
        worker.import_match.run("bad")
    assert waits == [5]


def test_a_job_waits_for_the_database(worker, monkeypatch):
    away = OperationalError("SELECT 1", {}, Exception("connection refused"))
    retries = []

    def run_attempt(_engine, _job_id):
        raise away

    def retry(exc, countdown):
        retries.append((exc, countdown))
        return Retry()

    monkeypatch.setattr(worker.import_match, "retry", retry)
    monkeypatch.setattr(worker, "run_attempt", run_attempt)
    with pytest.raises(Retry):
        worker.import_match.run("job-1")
    assert retries == [(away, 15)]
    # The database can be away for longer than a few retries.
    assert worker.import_match.max_retries is None


def test_the_api_sends_what_the_worker_knows(worker, monkeypatch):
    sent = []
    monkeypatch.setattr("celery.Celery.send_task", lambda _self, name, **k: sent.append((name, k)))
    job_queue.enqueue("redis://queue.test/0", "job-1")
    assert sent == [(worker.import_match.name, {"args": ["job-1"], "retry": False})]


def test_a_job_outlives_its_worker(worker):
    conf = worker.app.conf
    assert conf.task_acks_late
    assert conf.task_reject_on_worker_lost
    # A job must never be given to a second worker while the first one still works on it.
    assert conf.task_time_limit < conf.broker_transport_options["visibility_timeout"]
