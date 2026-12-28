"""The worker of the import jobs. It is started with

celery -A app.worker worker
"""

from functools import lru_cache

from celery import Task

from app.db import make_engine
from app.importing import MAX_ATTEMPTS, run_attempt
from app.job_queue import TASK, make_celery
from app.settings import WorkerSettings

WAIT_SECONDS = (5, 30)  # before the second and the third attempt


@lru_cache(maxsize=1)
def _engine():
    return make_engine(WorkerSettings().database_url)


app = make_celery(WorkerSettings().redis_url)


@app.task(name=TASK, bind=True, max_retries=MAX_ATTEMPTS)
def import_match(self: Task, job_id: str) -> None:
    if run_attempt(_engine(), job_id):
        raise self.retry(countdown=WAIT_SECONDS[min(self.request.retries, 1)])
