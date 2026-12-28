"""The queue of the import jobs (FR-08, NFR-10).

A job stays in the queue until its attempt is over. When the worker dies in the middle, the job goes
to the next one: at once when only its process died, else after VISIBILITY_SECONDS.
"""

from celery import Celery

TASK = "tacticlens.import_match"
SOFT_LIMIT_SECONDS, HARD_LIMIT_SECONDS, VISIBILITY_SECONDS = 540, 570, 600


def make_celery(redis_url: str) -> Celery:
    celery = Celery("tacticlens", broker=redis_url)
    celery.conf.update(
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        task_ignore_result=True,  # the status is in the database
        task_soft_time_limit=SOFT_LIMIT_SECONDS,
        task_time_limit=HARD_LIMIT_SECONDS,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
        broker_transport_options={
            "visibility_timeout": VISIBILITY_SECONDS,
            "socket_connect_timeout": 3,
            "socket_timeout": 10,
        },
    )
    return celery


def enqueue(redis_url: str, job_id: str) -> None:
    """Raises an error of the queue when it cannot be reached; it does not wait for it."""
    make_celery(redis_url).send_task(TASK, args=[job_id], retry=False)
