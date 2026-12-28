"""The players that a team can search: its library and the shared pool of open data (FR-32, FR-33).

The profiles of the library are counted from the stored events when they are asked for, so they
always fit the matches. Only the library of one team is ever read (NFR-02).
"""

from collections import Counter, defaultdict
from functools import lru_cache
from typing import Literal, NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.metrics import SHOOT_OUT
from app.models import Appearance, Event, Match, Player, Season
from tacticlens_ml import schema
from tacticlens_ml.scouting.pool import load_pool
from tacticlens_ml.scouting.profile import Totals, match_totals, profile
from tacticlens_ml.scouting.similarity import Candidate

# Two full matches. The pool asks for more; a team has fewer matches in its library.
MIN_MINUTES = 180
_COUNTED = ("pass", "shot", "tackle", "interception", "clearance", "dribble")


class Entry(NamedTuple):
    """One player in one season."""

    profile_id: str
    person: tuple[str, str]  # source and ID there: the same in the library and in the pool
    origin: Literal["library", "open_data"]
    source: str
    name: str
    team: str
    competition: str | None
    season: str
    gender: str | None
    position: str | None
    totals: Totals
    minutes_known: bool

    @property
    def has_profile(self) -> bool:
        # The players of the pool were chosen with a higher limit.
        return self.minutes_known and self.totals.minutes >= MIN_MINUTES

    def candidate(self) -> Candidate:
        return Candidate(self.profile_id, self.person, profile(self.totals, self.source))


@lru_cache(maxsize=1)
def pool() -> dict[str, tuple[Entry, Candidate]]:
    entries = [
        Entry(
            profile_id=p.profile_id,
            person=("statsbomb", p.player_id),
            origin="open_data",
            source="statsbomb",
            name=p.name,
            team=p.team,
            competition=p.competition,
            season=p.season,
            gender=p.gender,
            position=p.position,
            totals=p.totals,
            minutes_known=True,
        )
        for p in load_pool()
    ]
    return {e.profile_id: (e, e.candidate()) for e in entries}


def _event(row) -> schema.Event:
    """The part of the common schema that a profile needs; importing._event goes the other way."""
    is_pass, is_shot = row.type == "pass", row.type == "shot"
    return schema.Event.model_construct(
        type=schema.EventType(row.type),
        period=row.period,
        x=row.x,
        y=row.y,
        end_x=row.end_x,
        end_y=row.end_y,
        completed=row.outcome == "complete" if is_pass else None,
        # Which set piece it was makes no difference here.
        set_piece=None if row.situation == "open_play" else schema.SetPiece.FREE_KICK,
        shot_outcome=schema.ShotOutcome(row.outcome) if is_shot else None,
        xg=row.xg,
    )


def library(db: Session, team_id: str) -> dict[str, Entry]:
    """Every player in the matches of the team, the opponents included, once per season."""
    events: dict[tuple[str, str], list[schema.Event]] = defaultdict(list)
    columns = (Event.type, Event.period, Event.outcome, Event.situation, Event.xg)
    places = (Event.x, Event.y, Event.end_x, Event.end_y)
    for row in db.execute(
        select(Event.match_id, Event.player_id, *columns, *places)
        .join(Match, Match.match_id == Event.match_id)
        .where(
            Match.team_id == team_id,
            Event.player_id.is_not(None),
            Event.type.in_(_COUNTED),
            Event.period != SHOOT_OUT,
        )
    ):
        events[row.match_id, row.player_id].append(_event(row))

    seasons: dict[tuple[str, str], list] = defaultdict(list)
    for row in db.execute(
        select(Appearance, Match, Player, Season.label)
        .join(Match, Match.match_id == Appearance.match_id)
        .join(Player, Player.player_id == Appearance.player_id)
        .join(Season, Season.season_id == Match.season_id)
        .where(Match.team_id == team_id)
        .order_by(Match.match_date, Match.match_id)
    ):
        seasons[row.Match.season_id, row.Player.player_id].append(row)

    entries = {}
    for (season_id, player_id), rows in seasons.items():
        totals, teams, positions = Totals(), Counter(), Counter()
        for a, match, _, _ in rows:
            minutes = a.minutes_played or 0
            totals += match_totals(events[match.match_id, player_id], minutes)
            teams[match.home_team if a.side == "home" else match.away_team] += minutes
            positions[a.position] += minutes
        player = rows[-1].Player
        position = positions.most_common(1)[0][0]
        entry = Entry(
            profile_id=f"{season_id}:{player_id}",
            person=(player.source, player.source_player_id),
            origin="library",
            source=player.source,
            name=player.name,
            team=teams.most_common(1)[0][0],
            competition=None,
            season=rows[-1].label,
            gender=None,
            position=None if position == "-" else position,
            totals=totals,
            minutes_known=all(r.Appearance.minutes_played is not None for r in rows),
        )
        entries[entry.profile_id] = entry
    return entries
