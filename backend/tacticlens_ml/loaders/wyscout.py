"""Shots of the public Wyscout dataset (Pappalardo et al., 2019), used only to validate the xG model.

The files are the same ones that kloppy's `wyscout.load_open_data` reads.
"""

import re
from typing import Any

from ..fetch import fetch_bytes
from ..pitch import from_marks
from ..schema import BodyPart, Event, EventType, SetPiece, ShotOutcome

ATTRIBUTION = (
    "Pappalardo, L., Cintia, P., Rossi, A. et al. A public data set of spatio-temporal match events in "
    "soccer competitions. Sci Data 6, 236 (2019), CC BY 4.0"
)
_BASE = "https://raw.githubusercontent.com/koenvo/wyscout-soccer-match-event-dataset/main/processed-v2"

# StatsBomb Open Data has matches of these two, so they are not independent of the training data.
OVERLAPPING = {"World_Cup", "Spain"}

# Pitch markings in Wyscout's percentages; y grows from the left touchline.
_MARKS_X = (0, 6, 10, 16, 50, 84, 90, 94, 100)
_MARKS_Y = (0, 19, 37, 45, 55, 63, 81, 100)
_PERIODS = {"1H": 1, "2H": 2, "E1": 3, "E2": 4, "P": 5}
_SHOTS = {
    ("Shot", "Shot"): None,
    ("Free Kick", "Free kick shot"): SetPiece.FREE_KICK,
    ("Free Kick", "Penalty"): SetPiece.PENALTY,
}
_GOAL, _BLOCKED, _ACCURATE = 101, 2101, 1801
_BODY_PARTS = {401: BodyPart.LEFT_FOOT, 402: BodyPart.RIGHT_FOOT, 403: BodyPart.HEAD}
_WOODWORK = set(range(1217, 1224))


def convert_shot(record: dict[str, Any]) -> Event | None:
    """Convert one raw event when it is a shot."""
    key = (record["eventName"], record["subEventName"])
    if key not in _SHOTS:
        return None
    tags = {tag["id"] for tag in record["tags"]}
    if _GOAL in tags:
        outcome = ShotOutcome.GOAL
    elif _BLOCKED in tags:
        outcome = ShotOutcome.BLOCKED
    elif _ACCURATE in tags:
        outcome = ShotOutcome.SAVED
    elif tags & _WOODWORK:
        outcome = ShotOutcome.POST
    else:
        outcome = ShotOutcome.OFF_TARGET
    x = y = None
    if record["positions"]:
        start = record["positions"][0]
        x, y = from_marks(start["x"], start["y"], _MARKS_X, _MARKS_Y)
    return Event(
        event_id=str(record["id"]),
        type=EventType.SHOT,
        period=_PERIODS[record["matchPeriod"]],
        seconds=record["eventSec"],
        team_id=str(record["teamId"]),
        player_id=str(record["playerId"]),
        x=x,
        y=y,
        set_piece=_SHOTS[key],
        body_part=next((part for tag, part in _BODY_PARTS.items() if tag in tags), BodyPart.FOOT),
        shot_outcome=outcome,
    )


def match_index() -> dict[str, str]:
    """Match id -> competition of every match that does not overlap with StatsBomb Open Data."""
    index = fetch_bytes(f"{_BASE}/README.md").decode()
    rows = re.findall(r"\[(\d+)\]\(files.*?\|matches_(\w+)\.json\|", index)
    return {match_id: name for match_id, name in rows if name not in OVERLAPPING}


def events_url(match_id: str) -> str:
    return f"{_BASE}/files/{match_id}.json"
