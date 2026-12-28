"""Metrics of one match, counted from its events (FR-10, FR-11, FR-12).

The definitions are those of the Requirements Specification, section 2.1. This is a plain first
version, so that the metrics API (WBS-3.3) can answer. The metrics engine is WBS-3.1 and 3.2;
when it is there, it replaces compute_metrics, and nothing else has to change.
"""

from collections.abc import Callable, Sequence
from math import hypot

from app.models import Appearance, Event

LENGTH, WIDTH = 105.0, 68.0
SHOOT_OUT = 5  # the period of a penalty shoot-out; it counts for nothing here
DEFENSIVE = {"tackle", "interception", "challenge", "foul"}
# Everything else is an action with the ball (heatmap, average positions).
NOT_AN_ACTION = {"substitution", "card", "other"}

Values = dict[str, float | int | None]


def percent(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def is_progressive(e: Event) -> bool:
    """Completed, no set piece, and at least 25 % closer to the centre of the goal."""
    if (
        e.outcome != "complete"
        or e.situation != "open_play"
        or None in (e.x, e.y, e.end_x, e.end_y)
    ):
        return False
    before = hypot(LENGTH - e.x, WIDTH / 2 - e.y)
    after = hypot(LENGTH - e.end_x, WIDTH / 2 - e.end_y)
    return after <= 0.75 * before


def _passes(events: Sequence[Event]) -> list[Event]:
    return [e for e in events if e.type == "pass"]


def _pass_values(events: Sequence[Event]) -> Values:
    passes = _passes(events)
    return {
        "passes": len(passes),
        "passing_accuracy": percent(sum(p.outcome == "complete" for p in passes), len(passes)),
        "progressive_passes": sum(map(is_progressive, passes)),
    }


def _shot_values(events: Sequence[Event]) -> Values:
    shots = [e for e in events if e.type == "shot"]
    xg = [s.xg for s in shots]
    return {
        "shots": len(shots),
        "shots_on_target": sum(s.outcome in ("goal", "saved") for s in shots),
        "goals": sum(s.outcome == "goal" for s in shots),
        # Null as long as one shot has no xG: a part of the sum would look like the total.
        "xg": None if None in xg else round(sum(xg), 2),
    }


def _count(events: Sequence[Event], condition: Callable[[Event], bool]) -> int:
    return sum(e.x is not None and condition(e) for e in events)


def _team_values(own: Sequence[Event], other: Sequence[Event]) -> Values:
    own_passes, other_passes = _passes(own), _passes(other)
    shots = _shot_values(own)
    # The goals of a team are the score of the match, those of its players are not.
    shots["goals"] += sum(e.type == "own_goal" for e in other)
    # The opponent's own 60 % of the pitch, seen from each team's direction of attack.
    allowed = _count(other_passes, lambda p: p.x <= 0.6 * LENGTH)
    defended = _count(own, lambda e: e.type in DEFENSIVE and e.x >= 0.4 * LENGTH)
    own_third = _count(own_passes, lambda p: p.x >= LENGTH * 2 / 3)
    other_third = _count(other_passes, lambda p: p.x >= LENGTH * 2 / 3)
    return {
        "possession": percent(len(own_passes), len(own_passes) + len(other_passes)),
        **_pass_values(own),
        **shots,
        "ppda": round(allowed / defended, 1) if defended else None,
        "field_tilt": percent(own_third, own_third + other_third),
    }


def compute_metrics(events: Sequence[Event], line_up: Sequence[Appearance]) -> dict:
    events = [e for e in events if e.period != SHOOT_OUT]
    home = [e for e in events if e.side == "home"]
    away = [e for e in events if e.side == "away"]
    players = {}
    for a in line_up:
        own = [e for e in events if e.player_id == a.player_id]
        players[a.player_id] = {
            "minutes": a.minutes_played,
            **_pass_values(own),
            **_shot_values(own),
        }
    return {
        "teams": {"home": _team_values(home, away), "away": _team_values(away, home)},
        "players": players,
    }
