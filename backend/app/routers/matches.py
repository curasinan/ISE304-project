"""Matches and their metrics (WBS-3.3; FR-09, FR-13, and the data behind FR-18 to FR-21)."""

from collections import Counter, defaultdict
from statistics import fmean

from fastapi import APIRouter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import CurrentUser, Db, visible_match
from app.match_metrics import line_up, match_metrics
from app.metrics import LENGTH, NOT_AN_ACTION, SHOOT_OUT, WIDTH
from app.models import Event, Match, Membership, Player
from app.schemas import (
    HeatmapOut,
    MatchDetail,
    MatchMetricsOut,
    MatchPlayer,
    MatchSummary,
    PassLink,
    PassNetworkOut,
    PassNode,
    ShotOut,
    Side,
)

router = APIRouter(prefix="/api/matches", tags=["matches"])
STAFF = ("coach", "analyst")
COLUMNS, ROWS = 21, 14


@router.get("")
def list_matches(season_id: str, user: CurrentUser, db: Db) -> list[MatchSummary]:
    matches = db.scalars(
        select(Match)
        .join(Membership, Membership.team_id == Match.team_id)
        .where(Match.season_id == season_id, Membership.user_id == user.user_id)
        .order_by(Match.match_date.desc(), Match.match_id)
    )
    return [MatchSummary.model_validate(m) for m in matches]


@router.get("/{match_id}")
def get_match(match_id: str, user: CurrentUser, db: Db) -> MatchDetail:
    match = visible_match(db, user, match_id)
    periods = db.scalars(
        select(Event.period)
        .where(Event.match_id == match_id, Event.period != SHOOT_OUT)
        .distinct()
        .order_by(Event.period)
    )
    return MatchDetail(
        **MatchSummary.model_validate(match).model_dump(),
        team_id=match.team_id,
        season_label=match.season.label,
        periods=list(periods),
        players=[
            MatchPlayer(
                player_id=a.player_id,
                name=a.player.name,
                side=a.side,
                position=a.position,
                shirt_number=a.shirt_number,
            )
            for a in line_up(db, match_id)
        ],
    )


@router.delete("/{match_id}", status_code=204)
def delete_match(match_id: str, user: CurrentUser, db: Db) -> None:
    """Events, line-ups and metrics go with it (ON DELETE CASCADE)."""
    db.delete(visible_match(db, user, match_id, "coach"))
    db.commit()


@router.get("/{match_id}/shots")
def get_shots(match_id: str, user: CurrentUser, db: Db) -> list[ShotOut]:
    visible_match(db, user, match_id, *STAFF)
    rows = db.execute(
        select(Event, Player.name)
        .join(Player, Player.player_id == Event.player_id)
        .where(
            Event.match_id == match_id,
            Event.type == "shot",
            Event.period != SHOOT_OUT,
            Event.x.is_not(None),
            Event.y.is_not(None),
        )
        .order_by(Event.side.desc(), Event.period, Event.minute, Event.second)
    )
    return [
        ShotOut.model_validate({**e.__dict__, "player_name": name}, extra="ignore")
        for e, name in rows
    ]


def _actions(
    db: Session, match_id: str, side: Side, period: int | None, player_id: str | None = None
) -> list[Event]:
    query = select(Event).where(
        Event.match_id == match_id,
        Event.side == side,
        Event.type.not_in(NOT_AN_ACTION),
        Event.period != SHOOT_OUT,
        Event.x.is_not(None),
        Event.y.is_not(None),
    )
    if period is not None:
        query = query.where(Event.period == period)
    if player_id is not None:
        query = query.where(Event.player_id == player_id)
    return list(db.scalars(query))


@router.get("/{match_id}/heatmap")
def get_heatmap(
    match_id: str,
    side: Side,
    user: CurrentUser,
    db: Db,
    player_id: str | None = None,
    period: int | None = None,
) -> HeatmapOut:
    visible_match(db, user, match_id, *STAFF)
    actions = _actions(db, match_id, side, period, player_id)
    counts = [[0] * COLUMNS for _ in range(ROWS)]
    for e in actions:
        row = min(int(e.y / WIDTH * ROWS), ROWS - 1)
        column = min(int(e.x / LENGTH * COLUMNS), COLUMNS - 1)
        counts[row][column] += 1
    return HeatmapOut(events=len(actions), counts=counts)


@router.get("/{match_id}/pass-network")
def get_pass_network(
    match_id: str,
    side: Side,
    user: CurrentUser,
    db: Db,
    period: int | None = None,
    until_substitution: bool = False,
) -> PassNetworkOut:
    visible_match(db, user, match_id, *STAFF)
    first = db.execute(
        select(Event.period, Event.minute)
        .where(Event.match_id == match_id, Event.side == side, Event.type == "substitution")
        .order_by(Event.period, Event.minute)
        .limit(1)
    ).first()
    actions = _actions(db, match_id, side, period)
    if until_substitution and first is not None:
        actions = [e for e in actions if (e.period, e.minute) < tuple(first)]

    places: dict[str, list[Event]] = defaultdict(list)
    made, between = Counter(), Counter()
    for e in actions:
        if e.player_id is None:
            continue
        places[e.player_id].append(e)
        if e.type == "pass" and e.outcome == "complete":
            made[e.player_id] += 1
            if e.recipient_id and e.recipient_id != e.player_id:
                between[tuple(sorted((e.player_id, e.recipient_id)))] += 1
    # A player who only received passes has no action of his own, and so no place on the pitch.
    links = [
        PassLink(player_a=a, player_b=b, passes=n)
        for (a, b), n in sorted(between.items())
        if a in places and b in places
    ]
    nodes = [
        PassNode(
            player_id=player_id,
            x=round(fmean(e.x for e in own), 1),
            y=round(fmean(e.y for e in own), 1),
            passes=made[player_id],
        )
        for player_id, own in sorted(places.items())
    ]
    return PassNetworkOut(
        first_substitution=first.minute if first else None, nodes=nodes, links=links
    )


@router.get("/{match_id}/metrics")
def get_metrics(match_id: str, user: CurrentUser, db: Db) -> MatchMetricsOut:
    match = visible_match(db, user, match_id, *STAFF)
    return MatchMetricsOut.model_validate(match_metrics(db, match))
