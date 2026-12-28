"""The worker of the import jobs. It is started with

celery -A app.worker worker
"""

from functools import lru_cache

from celery import Task
from sqlalchemy.exc import OperationalError

from app.db import make_engine
from app.importing import run_attempt
from app.job_queue import TASK, make_celery
from app.settings import WorkerSettings

WAIT_SECONDS = (5, 30)  # before the second and the third attempt
DATABASE_WAIT_SECONDS = 15


@lru_cache(maxsize=1)
def _engine():
    return make_engine(WorkerSettings().database_url)


app = make_celery(WorkerSettings().redis_url)


# No limit here: run_attempt counts the attempts in the database.
@app.task(name=TASK, bind=True, max_retries=None)
def import_match(self: Task, job_id: str) -> None:
    try:
        again = run_attempt(_engine(), job_id)
    except OperationalError as e:  # the database is away; without this, the job leaves the queue
        raise self.retry(exc=e, countdown=DATABASE_WAIT_SECONDS) from e
    if again:
        raise self.retry(countdown=WAIT_SECONDS[min(self.request.retries, 1)])
