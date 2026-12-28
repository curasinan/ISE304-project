"""One import, from its job to the match in the library (WBS-2.3; FR-06 to FR-09, NFR-10).

The worker calls run_attempt. The match and the status "succeeded" are stored in one transaction, so
there is never a part of a match, and a match that is stored is never lost with its job.
"""

import gzip
import logging

import requests
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import Engine, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, undefer

from app import catalogue
from app.match_metrics import match_metrics
from app.metrics import SHOOT_OUT
from app.models import Appearance, Event, ImportJob, Match, Player, now
from tacticlens_ml import schema
from tacticlens_ml.template import MatchInfo, UploadError, read_upload
from tacticlens_ml.xg.model import add_xg

log = logging.getLogger("tacticlens.import")

MAX_ATTEMPTS = 3
# Minutes before each period; stoppage time counts on, as in "45+2".
MINUTES_BEFORE = {1: 0, 2: 45, 3: 90, 4: 105, 5: 120}
_OUTCOMES = {schema.ShotOutcome.OTHER: "off_target"}
_SHOT_SITUATIONS = {"corner", "free_kick", "penalty"}


def pack(data: bytes) -> bytes:
    return gzip.compress(data, compresslevel=5)


def run_attempt(engine: Engine, job_id: str) -> bool:
    """One attempt; True when another one should follow. A finished job is left alone."""
    with Session(engine, expire_on_commit=False) as db:
        job = db.scalar(select(ImportJob).filter_by(job_id=job_id).with_for_update())
        if job is None or job.status in ("succeeded", "failed"):
            return False
        if job.attempts >= MAX_ATTEMPTS:  # the last attempt ended together with its worker
            _finish(db, job, "failed", "The import stopped unexpectedly.")
            return False
        job.attempts += 1
        job.status, job.updated_at = "running", now()
        db.commit()
        try:
            match = _store(db, job, add_xg(_load(db, job)))
        except Exception as e:
            db.rollback()
            if isinstance(e, IntegrityError) and (stored := stored_match(db, job)):
                # The same match came in through another job in the meantime.
                job.match_id, job.file = stored.match_id, None
                _finish(db, job, "succeeded", None)
                return False
            log.warning("import %s, attempt %s failed", job_id, job.attempts, exc_info=e)
            again = job.attempts < MAX_ATTEMPTS
            _finish(db, job, "queued" if again else "failed", _reason(e))
            return again
        try:
            match_metrics(db, match)  # NFR-06; without this, the first reader computes them
        except Exception:
            log.exception("metrics of match %s", match.match_id)
        return False


def _finish(db: Session, job: ImportJob, status: str, reason: str | None) -> None:
    job.status, job.error_message, job.updated_at = status, reason, now()
    db.commit()


def _reason(e: Exception) -> str:
    """For the user: what went wrong, without the insides of the system."""
    match e:
        case requests.RequestException():
            return "The data source could not be reached."
        case SoftTimeLimitExceeded():
            return "The import took too long."
        case UploadError():
            return f"The file is not valid: {e}"[:1000]
        case LookupError() | ValueError():
            return "The data of this match are incomplete or have an unknown format."
    return "Something went wrong while the match was stored."


def stored_match(db: Session, job: ImportJob) -> Match | None:
    return db.scalar(
        select(Match).filter_by(
            team_id=job.team_id, source=job.source, source_match_id=job.source_match_id
        )
    )


def _load(db: Session, job: ImportJob) -> schema.Match:
    if job.source != "upload":
        return catalogue.SOURCES[job.source].load(job.params)
    data = db.scalar(
        select(ImportJob).filter_by(job_id=job.job_id).options(undefer(ImportJob.file))
    ).file
    info = MatchInfo(match_id=job.source_match_id, home=job.params["home"], away=job.params["away"])
    return read_upload(gzip.decompress(data), job.params["file_name"], info)


def _source_player_id(match: schema.Match, player: schema.Player) -> str:
    """An ID that means the same person in every match of the source."""
    if match.source == "metrica":  # anonymous: "Player1" is somebody else in the next game
        return f"{match.match_id}/{player.player_id}"
    if match.source == "upload":  # known by name only
        team = match.home if player.team_id == match.home.team_id else match.away
        return f"{team.name}/{player.name}"
    return player.player_id


def _players(db: Session, job: ImportJob, match: schema.Match) -> dict[str, str]:
    """The ID in the database for each player of the match; new players are added."""
    wanted = {_source_player_id(match, p): p for p in match.players}
    known = {
        p.source_player_id: p.player_id
        for p in db.scalars(select(Player).filter_by(team_id=job.team_id, source=match.source))
    }
    for source_id, p in wanted.items():
        if source_id not in known:
            row = Player(
                team_id=job.team_id, source=match.source, source_player_id=source_id, name=p.name
            )
            db.add(row)
            db.flush()
            known[source_id] = row.player_id
    return {p.player_id: known[source_id] for source_id, p in wanted.items()}


def _score(match: schema.Match, team_id: str) -> int:
    return sum(
        (e.type == "own_goal" and e.team_id == match.opponent(team_id))
        or (e.type == "shot" and e.shot_outcome == "goal" and e.team_id == team_id)
        for e in match.events
        if e.period != SHOOT_OUT
    )


def _store(db: Session, job: ImportJob, match: schema.Match) -> Match:
    """Adds the match and finishes the job, in one transaction."""
    line_up = {}
    if job.source != "upload":
        line_up = catalogue.SOURCES[job.source].line_up(job.params)
    row = Match(
        team_id=job.team_id,
        season_id=job.season_id,
        source=job.source,
        source_match_id=job.source_match_id,
        home_team=match.home.name,
        away_team=match.away.name,
        home_score=_score(match, match.home.team_id),
        away_score=_score(match, match.away.team_id),
        match_date=match.match_date or job.match_date,
        # The frames themselves are not stored: the replay (FR-22) is optional and not there yet.
        has_tracking=match.has_tracking,
    )
    db.add(row)
    db.flush()  # a second import of the same match stops here

    sides = {match.home.team_id: "home", match.away.team_id: "away"}
    ids = _players(db, job, match)
    active = {e.player_id for e in match.events}
    for order, p in enumerate(match.players):
        if p.seconds_played == 0 and p.player_id not in active:
            continue  # on the bench for the whole match
        entry = line_up.get(p.player_id, catalogue.LineUpEntry(None, None))
        minutes = None if p.seconds_played is None else round(p.seconds_played / 60)
        db.add(
            Appearance(
                match_id=row.match_id,
                player_id=ids[p.player_id],
                side=sides[p.team_id],
                position=entry.position or "-",
                shirt_number=entry.shirt_number,
                line_up_order=order,
                minutes_played=minutes,
            )
        )
    events = [
        _event(row.match_id, e, sides[e.team_id], ids) for e in match.events if e.team_id in sides
    ]
    if events:
        db.execute(insert(Event), events)
    job.match_id, job.file = row.match_id, None
    job.status, job.error_message, job.updated_at = "succeeded", None, now()
    db.commit()
    return row


def _event(match_id: str, e: schema.Event, side: str, ids: dict[str, str]) -> dict:
    """The columns of one event."""
    outcome = body_part = situation = None
    if e.type == "pass":
        outcome = "complete" if e.completed else "incomplete"
        situation = e.set_piece or "open_play"
        body_part = e.body_part
    elif e.type == "shot":
        outcome = _OUTCOMES.get(e.shot_outcome, e.shot_outcome)
        body_part = e.body_part or "other"
        situation = e.set_piece or "open_play"
        if e.set_piece and e.set_piece not in _SHOT_SITUATIONS:
            situation = "other"
    minute, second = divmod(int(e.seconds), 60)
    return {
        "match_id": match_id,
        "player_id": ids.get(e.player_id),
        "recipient_id": ids.get(e.related_player_id),
        "side": side,
        "period": e.period,
        # The first minute of a match is minute 1.
        "minute": MINUTES_BEFORE[e.period] + minute + 1,
        "second": second,
        "type": str(e.type),
        "outcome": str(outcome) if outcome else None,
        "x": e.x,
        "y": e.y,
        "end_x": e.end_x,
        "end_y": e.end_y,
        "body_part": str(body_part) if body_part else None,
        "situation": str(situation) if situation else None,
        "xg": e.xg,
    }
