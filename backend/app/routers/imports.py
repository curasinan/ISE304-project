"""Imports from open data and from files (WBS-2.3; FR-06 to FR-08; UC-04, UC-05)."""

import hashlib
import json
import logging
from datetime import date, timedelta
from typing import Annotated, Literal

import requests
from fastapi import APIRouter, Form, Response, UploadFile
from kombu.exceptions import OperationalError
from redis.exceptions import RedisError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import catalogue
from app.deps import Config, CurrentUser, Db, team_membership
from app.errors import ApiError, forbidden
from app.importing import MAX_ATTEMPTS, pack, stored_match
from app.job_queue import VISIBILITY_SECONDS, enqueue
from app.models import ImportJob, Match, Membership, Season, User, now
from app.routers.matches import STAFF
from app.schemas import CatalogueOut, ImportJobOut, ImportRequest, OfferOut
from app.settings import Settings
from tacticlens_ml.template import (
    MAX_BYTES,
    Issue,
    MatchInfo,
    UploadError,
    read_upload,
    template_csv,
    template_json,
)

log = logging.getLogger("tacticlens.import")
router = APIRouter(prefix="/api", tags=["imports"])

Source = Literal["statsbomb", "metrica", "idsse"]
TeamName = Annotated[str, Form(min_length=1, max_length=99)]
# A job without any news for this long was lost together with the queue.
STALE = timedelta(seconds=2 * VISIBILITY_SECONDS)
LISTED = 50
# A real match has less than 5,000. More would only keep the worker and every reader busy.
MAX_EVENTS = 20_000


def _from_source(read, *args):
    try:
        return read(*args)
    except requests.RequestException as e:
        log.warning("data source not reachable", exc_info=e)
        raise ApiError(
            502, "source_unavailable", "The data source cannot be reached. Please try again."
        ) from None


@router.get("/import-sources/{source}/matches")
def list_offers(
    source: Source, team_id: str, user: CurrentUser, db: Db, search: str = ""
) -> CatalogueOut:
    team_membership(db, user, team_id, *STAFF)
    found = _from_source(catalogue.search, source, search[:200])
    shown = found[:LISTED]
    rows = db.execute(
        select(Match.source_match_id, Match.match_id).where(
            Match.team_id == team_id,
            Match.source == source,
            Match.source_match_id.in_([o.source_match_id for o in shown]),
        )
    )
    in_library = {row.source_match_id: row.match_id for row in rows}
    return CatalogueOut(
        attribution=catalogue.SOURCES[source].attribution,
        total=len(found),
        matches=[
            OfferOut(**o._asdict(), match_id=in_library.get(o.source_match_id)) for o in shown
        ],
    )


@router.post("/imports", status_code=202)
def start_import(body: ImportRequest, user: CurrentUser, db: Db, settings: Config) -> ImportJobOut:
    _check_target(db, user, body.team_id, body.season_id)
    offer = _from_source(catalogue.find, body.source, body.source_match_id)
    if offer is None:
        raise ApiError(
            404, "source_match_not_found", "The source has no such match.", "source_match_id"
        )
    match_date = offer.match_date or body.match_date
    if match_date is None:
        raise ApiError(
            422,
            "invalid_input",
            "This source has no date for the match. Enter the date.",
            "match_date",
        )
    job = ImportJob(
        team_id=body.team_id,
        season_id=body.season_id,
        source=body.source,
        source_match_id=offer.source_match_id,
        title=f"{offer.home_team} - {offer.away_team}",
        params=offer.params,
        match_date=match_date,
    )
    return _create(db, settings, user, job)


@router.post("/imports/upload", status_code=202)
def upload_match(
    team_id: Annotated[str, Form()],
    season_id: Annotated[str, Form()],
    home_team: TeamName,
    away_team: TeamName,
    match_date: Annotated[date, Form()],
    file: UploadFile,
    user: CurrentUser,
    db: Db,
    settings: Config,
) -> ImportJobOut:
    _check_target(db, user, team_id, season_id)
    if file.size is None or file.size > MAX_BYTES:
        size = MAX_BYTES // 1024**2
        raise ApiError(
            413,
            "file_too_large",
            f"The file is too large. CSV and JSON files of at most {size} MB are accepted.",
            "file",
        )
    data = file.file.read()
    home, away = home_team.strip(), away_team.strip()
    name = file.filename or ""
    try:
        match = read_upload(data, name, MatchInfo(match_id="new", home=home, away=away))
        if len(match.events) > MAX_EVENTS:
            text = f"{len(match.events)} events, a match can have at most {MAX_EVENTS}"
            raise UploadError([Issue(row=None, field=None, message=text)])
    except UploadError as e:
        problems = "1 problem" if len(e.issues) == 1 else f"{len(e.issues)} problems"
        raise ApiError(
            422,
            "invalid_file",
            f"The file has {problems}. Nothing was imported.",
            "file",
            issues=[issue.model_dump() for issue in e.issues],
        ) from None
    # The same file for the same match is the same match.
    identity = json.dumps([home, away, match_date.isoformat()]).encode() + data
    job = ImportJob(
        team_id=team_id,
        season_id=season_id,
        source="upload",
        source_match_id=hashlib.sha256(identity).hexdigest(),
        title=f"{home} - {away}",
        params={"home": home, "away": away, "file_name": f"match.{name.rsplit('.', 1)[-1]}"},
        match_date=match_date,
        file=pack(data),
    )
    return _create(db, settings, user, job)


def _check_target(db: Session, user: User, team_id: str, season_id: str) -> None:
    team_membership(db, user, team_id, *STAFF)
    if not db.scalar(select(Season).filter_by(season_id=season_id, team_id=team_id)):
        raise ApiError(404, "season_not_found", "The team has no such season.", "season_id")


def _create(db: Session, settings: Settings, user: User, job: ImportJob) -> ImportJobOut:
    if match := stored_match(db, job):
        raise ApiError(
            409,
            "match_exists",
            "This match is in your library already.",
            match_id=match.match_id,
        )
    active = db.scalar(
        select(ImportJob.job_id).where(
            ImportJob.team_id == job.team_id,
            ImportJob.source == job.source,
            ImportJob.source_match_id == job.source_match_id,
            ImportJob.status.in_(("queued", "running")),
            ImportJob.updated_at > now() - STALE,
        )
    )
    if active:
        raise ApiError(
            409, "import_running", "This match is being imported already.", job_id=active
        )
    job.requested_by = user.user_id
    db.add(job)
    db.commit()
    try:
        _send(settings, job)
    except ApiError:
        db.delete(job)
        db.commit()
        raise
    return _out(db, job)


def _send(settings: Settings, job: ImportJob) -> None:
    try:
        if not settings.redis_url:
            raise OperationalError("REDIS_URL is not set")
        enqueue(settings.redis_url, job.job_id)
    except (OperationalError, RedisError, OSError) as e:
        log.error("the queue cannot be reached: %s", e)
        raise ApiError(
            503,
            "queue_unavailable",
            "The import cannot be started at the moment. Please try again later.",
        ) from None


def _is_retryable(job: ImportJob) -> bool:
    waiting = job.status in ("queued", "running")
    return job.status == "failed" or (waiting and job.updated_at <= now() - STALE)


def _out(db: Session, job: ImportJob) -> ImportJobOut:
    author = db.get(User, job.requested_by) if job.requested_by else None
    return ImportJobOut(
        job_id=job.job_id,
        team_id=job.team_id,
        season_id=job.season_id,
        source=job.source,
        title=job.title,
        status=job.status,
        attempts=job.attempts,
        max_attempts=MAX_ATTEMPTS,
        error_message=job.error_message,
        match_id=job.match_id,
        requested_by=author.name if author else None,
        created_at=job.created_at,
        updated_at=job.updated_at,
        can_retry=_is_retryable(job),
    )


@router.get("/imports/template.csv", response_class=Response)
def csv_template() -> Response:
    return _download(template_csv(), "text/csv", "csv")


@router.get("/imports/template.json", response_class=Response)
def json_template() -> Response:
    return _download(template_json(), "application/json", "json")


def _download(text: str, media_type: str, ending: str) -> Response:
    headers = {"Content-Disposition": f'attachment; filename="tacticlens-template.{ending}"'}
    return Response(text, media_type=media_type, headers=headers)


@router.get("/imports")
def list_jobs(team_id: str, user: CurrentUser, db: Db) -> list[ImportJobOut]:
    team_membership(db, user, team_id, *STAFF)
    jobs = db.scalars(
        select(ImportJob)
        .filter_by(team_id=team_id)
        .order_by(ImportJob.created_at.desc())
        .limit(LISTED)
    )
    return [_out(db, job) for job in jobs]


def _visible_job(db: Session, user: User, job_id: str) -> ImportJob:
    found = db.execute(
        select(ImportJob, Membership.role)
        .join(Membership, Membership.team_id == ImportJob.team_id)
        .where(ImportJob.job_id == job_id, Membership.user_id == user.user_id)
    ).first()
    if found is None:
        raise ApiError(404, "job_not_found", "This import does not exist.")
    if found.role not in STAFF:
        raise forbidden()
    return found[0]


@router.get("/imports/{job_id}")
def get_job(job_id: str, user: CurrentUser, db: Db) -> ImportJobOut:
    return _out(db, _visible_job(db, user, job_id))


@router.post("/imports/{job_id}/retry", status_code=202)
def retry_import(job_id: str, user: CurrentUser, db: Db, settings: Config) -> ImportJobOut:
    job = _visible_job(db, user, job_id)
    before = job.updated_at
    # The time in the condition lets only one of two clicks through.
    changed = _is_retryable(job) and db.execute(
        update(ImportJob)
        .where(ImportJob.job_id == job_id, ImportJob.updated_at == before)
        .values(status="queued", attempts=0, error_message=None, updated_at=now())
    )
    if not changed or not changed.rowcount:
        raise ApiError(409, "not_retryable", "Only a failed import can be started again.")
    db.commit()
    db.refresh(job)
    try:
        _send(settings, job)
    except ApiError as e:
        job.status, job.error_message = "failed", e.message
        db.commit()
        raise
    return _out(db, job)
