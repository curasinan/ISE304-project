"""Team metrics and player summaries per match and season, from the events of the common schema.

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
    passes_completed: int
    pass_accuracy: float | None
    progressive_passes: int
    shots: int
    shots_on_target: int
    goals: int  # own goals are not goals of a player
    xg: float | None
    shots_without_xg: int


class PlayerSeason(PlayerSummary):
    matches: int  # in which the player was on the pitch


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


def _pass_values(events: Iterable[Event]) -> dict[str, float | None]:
    passes = _of_type(events, EventType.PASS)
    completed = sum(p.completed for p in passes)
    return {
        "passes": len(passes),
        "passes_completed": completed,
        "pass_accuracy": _ratio(completed, len(passes)),
        "progressive_passes": sum(map(is_progressive, passes)),
    }


def _shot_values(events: Iterable[Event]) -> dict[str, float | None]:
    shots = _of_type(events, EventType.SHOT)
    xg, shots_without_xg = _xg(shots)
    return {
        "shots": len(shots),
        "shots_on_target": sum(s.shot_outcome in ON_TARGET for s in shots),
        "goals": sum(s.shot_outcome is ShotOutcome.GOAL for s in shots),
        "xg": xg,
        "shots_without_xg": shots_without_xg,
    }


def _team_metrics(team_id: str, own: list[Event], other: list[Event]) -> TeamMetrics:
    passes, other_passes = _of_type(own, EventType.PASS), _of_type(other, EventType.PASS)
    shot_values = _shot_values(own)
    own_goals_for = len(_of_type(other, EventType.OWN_GOAL))

    # Both sides of PPDA describe the same part of the pitch, each in the coordinates of its own team.
    build_up = sum(p.x is not None and p.x <= PPDA_ZONE for p in other_passes)
    pressure = sum(e.type in DEFENSIVE_ACTIONS and e.x is not None and e.x >= LENGTH - PPDA_ZONE for e in own)
    final_third, other_final_third = (
        sum(p.x is not None and p.x >= FINAL_THIRD_X for p in group) for group in (passes, other_passes)
    )
    shot_values["goals"] += own_goals_for
    return TeamMetrics(
        team_id=team_id,
        **_pass_values(own),
        **shot_values,
        possession=_ratio(len(passes), len(passes) + len(other_passes)),
        own_goals_for=own_goals_for,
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
        players.append(
            PlayerSummary(
                player_id=player.player_id,
                name=player.name,
                team_id=player.team_id,
                minutes=None if player.seconds_played is None else player.seconds_played / 60,
                **_pass_values(events),
                **_shot_values(events),
            )
        )
    return MatchMetrics(match_id=match.match_id, attribution=match.attribution, teams=teams, players=players)


def season_summaries(matches: Iterable[MatchMetrics]) -> list[PlayerSeason]:
    """One summary per player and team over the given matches, which the caller picks from one season.

    Ratios come from the summed counts. The minutes are None when they are unknown for one of the matches,
    because a part of the sum would look like the total. A player who stayed on the bench has no row.
    """
    seen: set[str] = set()
    parts: dict[tuple[str, str], list[PlayerSummary]] = defaultdict(list)
    for match in matches:
        if match.match_id in seen:
            raise ValueError(f"match {match.match_id} is given twice")
        seen.add(match.match_id)
        for player in match.players:
            if player.minutes != 0:
                parts[player.team_id, player.player_id].append(player)

    seasons = []
    for (team_id, player_id), rows in parts.items():
        totals = {
            name: sum(getattr(r, name) for r in rows)
            for name in (
                "passes",
                "passes_completed",
                "progressive_passes",
                "shots",
                "shots_on_target",
                "goals",
                "shots_without_xg",
            )
        }
        known = totals["shots"] - totals["shots_without_xg"]
        minutes = [r.minutes for r in rows]
        seasons.append(
            PlayerSeason(
                player_id=player_id,
                name=rows[-1].name,
                team_id=team_id,
                matches=len(rows),
                minutes=None if None in minutes else sum(minutes),
                pass_accuracy=_ratio(totals["passes_completed"], totals["passes"]),
                xg=sum(r.xg or 0 for r in rows) if known or not totals["shots"] else None,
                **totals,
            )
        )
    return seasons
