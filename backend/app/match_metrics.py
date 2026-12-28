"""The line-up and the stored metrics of a match, for the API and for the import worker."""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.metrics import compute_metrics
from app.models import Appearance, Event, Match, MetricResult, now


def line_up(db: Session, match_id: str) -> list[Appearance]:
    """Home team first, each team in line-up order."""
    return list(
        db.scalars(
            select(Appearance)
            .filter_by(match_id=match_id)
            .options(joinedload(Appearance.player))
            .order_by(Appearance.side.desc(), Appearance.line_up_order)
        )
    )


def match_metrics(db: Session, match: Match) -> dict:
    """The stored result, or a new one when the match data changed since (FR-13)."""
    stored = db.scalar(select(MetricResult).filter_by(match_id=match.match_id, scope="match"))
    if stored and stored.data_version == match.data_version:
        return stored.metrics
    events = db.scalars(select(Event).filter_by(match_id=match.match_id)).all()
    metrics = compute_metrics(events, line_up(db, match.match_id))
    if stored is None:
        stored = MetricResult(match_id=match.match_id, scope="match")
        db.add(stored)
    stored.metrics, stored.data_version, stored.computed_at = metrics, match.data_version, now()
    try:
        db.commit()
    except IntegrityError:  # another request stored the same result in the same moment
        db.rollback()
    return metrics
