"""The statistical profile of a player in one season (WBS-8.1, FR-32).

A profile is a list of measures that do not depend on how much a player played: values per 90 minutes,
one share, and the usual place on the pitch. It is counted in the same way for the open data and for the
matches of a team.
"""

from collections.abc import Iterable

from pydantic import BaseModel

from ..metrics import pass_values, shot_values
from ..pitch import GOAL_Y
from ..schema import SHOOTOUT_PERIOD, Event, EventType

MEASURES = {
    "passes": "Passes per 90 minutes",
    "pass_accuracy": "Share of completed passes",
    "progressive_passes": "Progressive passes per 90 minutes",
    "shots": "Shots per 90 minutes",
    "xg": "xG per 90 minutes",
    "defensive_actions": "Tackles and interceptions per 90 minutes",
    "clearances": "Clearances per 90 minutes",
    "dribbles": "Attempted dribbles per 90 minutes",
    "advance": "Usual distance from the own goal line in metres, where the passes start",
    "width": "Usual distance from the middle of the pitch in metres, where the passes start",
}
# What a source never records is unknown, not zero.
NOT_RECORDED = {
    "idsse": {"clearances", "dribbles"},
    "sample": {"clearances", "dribbles"},
}
_PER_90 = ("passes", "progressive_passes", "shots", "xg", "defensive_actions", "clearances", "dribbles")
_DEFENSIVE = {EventType.TACKLE, EventType.INTERCEPTION}


class Totals(BaseModel):
    """What a player did in one or more matches. Sums can be added, ratios cannot."""

    matches: int = 0
    minutes: float = 0
    passes: int = 0
    passes_completed: int = 0
    progressive_passes: int = 0
    shots: int = 0
    shots_on_target: int = 0
    goals: int = 0
    xg: float = 0
    shots_without_xg: int = 0
    defensive_actions: int = 0
    clearances: int = 0
    dribbles: int = 0
    placed_passes: int = 0
    advance_sum: float = 0
    width_sum: float = 0

    def __add__(self, other: "Totals") -> "Totals":
        return Totals(**{name: getattr(self, name) + getattr(other, name) for name in Totals.model_fields})


def match_totals(events: Iterable[Event], minutes: float) -> Totals:
    """The totals of one player in one match, from the player's own events."""
    events = [e for e in events if e.period != SHOOTOUT_PERIOD]
    placed = [e for e in events if e.type is EventType.PASS and e.x is not None and e.y is not None]
    passes, shots = pass_values(events), shot_values(events)
    del passes["pass_accuracy"]
    shots["xg"] = shots["xg"] or 0
    return Totals(
        matches=1,
        minutes=minutes,
        **passes,
        **shots,
        defensive_actions=sum(e.type in _DEFENSIVE for e in events),
        clearances=sum(e.type is EventType.CLEARANCE for e in events),
        dribbles=sum(e.type is EventType.DRIBBLE for e in events),
        placed_passes=len(placed),
        advance_sum=sum(e.x for e in placed),
        width_sum=sum(abs(e.y - GOAL_Y) for e in placed),
    )


def profile(totals: Totals, source: str) -> dict[str, float | None]:
    """The value of each measure; None when it is unknown."""

    def per_90(value: float) -> float | None:
        return value * 90 / totals.minutes if totals.minutes else None

    values = {name: per_90(getattr(totals, name)) for name in _PER_90}
    if totals.shots_without_xg:
        values["xg"] = None  # a part of the sum would look like the total
    values["pass_accuracy"] = totals.passes_completed / totals.passes if totals.passes else None
    for name in ("advance", "width"):
        total = getattr(totals, f"{name}_sum")
        values[name] = total / totals.placed_passes if totals.placed_passes else None
    for name in NOT_RECORDED.get(source, ()):
        values[name] = None
    return {name: values[name] for name in MEASURES}
