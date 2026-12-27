"""Team metrics and player summaries, computed from the events of the common schema.

The penalty shootout is left out of every metric. A ratio is None when its denominator is zero.
"""

from collections import defaultdict
from collections.abc import Iterable

from pydantic import BaseModel

from .pitch import LENGTH, goal_distance
from .schema import SHOOTOUT_PERIOD, Event, EventType, Match, ShotOutcome

PPDA_ZONE = 0.6 * LENGTH
FINAL_THIRD_X = LENGTH * 2 / 3
PROGRESSIVE_SHARE = 0.25
DEFENSIVE_ACTIONS = {EventType.TACKLE, EventType.INTERCEPTION, EventType.CHALLENGE, EventType.FOUL}
ON_TARGET = {ShotOutcome.GOAL, ShotOutcome.SAVED}


class TeamMetrics(BaseModel):
    team_id: str
    passes: int
    passes_completed: int
    pass_accuracy: float | None
    progressive_passes: int
    possession: float | None
    shots: int
    shots_on_target: int
    goals: int  # own goals of the opponent included, so this is the score of the match
    own_goals_for: int
    xg: float | None  # None when no shot has an xG although there are shots
    shots_without_xg: int
    ppda: float | None
    field_tilt: float | None


class PlayerSummary(BaseModel):
    player_id: str
    name: str
    team_id: str
    minutes: float | None  # None when the source has no line-ups
    passes: int
    progressive_passes: int
    shots: int
    goals: int
    xg: float | None


class MatchMetrics(BaseModel):
    match_id: str
    attribution: str
    teams: list[TeamMetrics]
    players: list[PlayerSummary]


def is_progressive(event: Event) -> bool:
    """A completed pass from open play that brings the ball at least 25 % closer to the centre of the goal."""
    if event.type is not EventType.PASS or not event.completed or event.set_piece is not None:
        return False
    if None in (event.x, event.y, event.end_x, event.end_y):
        return False
    before, after = goal_distance(event.x, event.y), goal_distance(event.end_x, event.end_y)
    return before > 0 and after <= (1 - PROGRESSIVE_SHARE) * before


def _ratio(part: float, whole: float) -> float | None:
    return part / whole if whole else None


def _xg(shots: list[Event]) -> tuple[float | None, int]:
    known = [s.xg for s in shots if s.xg is not None]
    return (sum(known) if known or not shots else None), len(shots) - len(known)


def _of_type(events: Iterable[Event], event_type: EventType) -> list[Event]:
    return [e for e in events if e.type is event_type]


def _team_metrics(team_id: str, own: list[Event], other: list[Event]) -> TeamMetrics:
    passes, other_passes = _of_type(own, EventType.PASS), _of_type(other, EventType.PASS)
    shots = _of_type(own, EventType.SHOT)
    completed = sum(p.completed for p in passes)
    own_goals_for = len(_of_type(other, EventType.OWN_GOAL))

    # Both sides of PPDA describe the same part of the pitch, each in the coordinates of its own team.
    build_up = sum(p.x is not None and p.x <= PPDA_ZONE for p in other_passes)
    pressure = sum(e.type in DEFENSIVE_ACTIONS and e.x is not None and e.x >= LENGTH - PPDA_ZONE for e in own)
    final_third, other_final_third = (
        sum(p.x is not None and p.x >= FINAL_THIRD_X for p in group) for group in (passes, other_passes)
    )
    xg, shots_without_xg = _xg(shots)
    return TeamMetrics(
        team_id=team_id,
        passes=len(passes),
        passes_completed=completed,
        pass_accuracy=_ratio(completed, len(passes)),
        progressive_passes=sum(map(is_progressive, passes)),
        possession=_ratio(len(passes), len(passes) + len(other_passes)),
        shots=len(shots),
        shots_on_target=sum(s.shot_outcome in ON_TARGET for s in shots),
        goals=sum(s.shot_outcome is ShotOutcome.GOAL for s in shots) + own_goals_for,
        own_goals_for=own_goals_for,
        xg=xg,
        shots_without_xg=shots_without_xg,
        ppda=_ratio(build_up, pressure),
        field_tilt=_ratio(final_third, final_third + other_final_third),
    )


def match_metrics(match: Match) -> MatchMetrics:
    """All metrics of a match. Run `xg.model.add_xg` first when the shots have no xG yet."""
    by_team: dict[str, list[Event]] = defaultdict(list)
    by_player: dict[tuple[str, str], list[Event]] = defaultdict(list)
    for event in match.events:
        if event.period == SHOOTOUT_PERIOD or event.team_id is None:
            continue
        by_team[event.team_id].append(event)
        if event.player_id is not None:
            by_player[event.team_id, event.player_id].append(event)

    teams = [
        _team_metrics(t.team_id, by_team[t.team_id], by_team[match.opponent(t.team_id)])
        for t in (match.home, match.away)
    ]
    players = []
    for player in match.players:
        events = by_player[player.team_id, player.player_id]
        shots = _of_type(events, EventType.SHOT)
        players.append(
            PlayerSummary(
                player_id=player.player_id,
                name=player.name,
                team_id=player.team_id,
                minutes=None if player.seconds_played is None else player.seconds_played / 60,
                passes=len(_of_type(events, EventType.PASS)),
                progressive_passes=sum(map(is_progressive, events)),
                shots=len(shots),
                goals=sum(s.shot_outcome is ShotOutcome.GOAL for s in shots),
                xg=_xg(shots)[0],
            )
        )
    return MatchMetrics(match_id=match.match_id, attribution=match.attribution, teams=teams, players=players)
