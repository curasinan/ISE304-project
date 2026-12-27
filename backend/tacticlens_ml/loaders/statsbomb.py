"""StatsBomb Open Data -> common schema. The file locations come from statsbombpy."""

from collections.abc import Iterable
from datetime import date
from typing import Any

from statsbombpy.config import OPEN_DATA_PATHS

from ..fetch import fetch_json
from ..pitch import from_marks
from ..playing_time import Change, seconds_played
from ..schema import BodyPart, Event, EventType, Match, Player, SetPiece, ShotOutcome, Team

ATTRIBUTION = "Data provided by StatsBomb (StatsBomb Open Data, https://github.com/statsbomb/open-data)"

# Pitch markings on the 120 x 80 yard StatsBomb pitch; y grows from the left touchline.
_MARKS_X = (0, 6, 12, 18, 60, 102, 108, 114, 120)
_MARKS_Y = (0, 18, 30, 36, 44, 50, 62, 80)

_TYPES = {
    "Pass": EventType.PASS,
    "Shot": EventType.SHOT,
    "Own Goal Against": EventType.OWN_GOAL,
    "Carry": EventType.CARRY,
    "Dribble": EventType.DRIBBLE,
    "Interception": EventType.INTERCEPTION,
    "Dribbled Past": EventType.CHALLENGE,
    "Foul Committed": EventType.FOUL,
    "Clearance": EventType.CLEARANCE,
    "Block": EventType.BLOCK,
    "Ball Recovery": EventType.RECOVERY,
    "Dispossessed": EventType.BALL_LOST,
    "Miscontrol": EventType.BALL_LOST,
    "Goal Keeper": EventType.GOALKEEPER,
    "Bad Behaviour": EventType.CARD,
    "Substitution": EventType.SUBSTITUTION,
}
_DUELS = {"Tackle": EventType.TACKLE, "Aerial Lost": EventType.AERIAL}
_SET_PIECES = {
    "Kick Off": SetPiece.KICK_OFF,
    "Goal Kick": SetPiece.GOAL_KICK,
    "Corner": SetPiece.CORNER,
    "Free Kick": SetPiece.FREE_KICK,
    "Throw-in": SetPiece.THROW_IN,
    "Penalty": SetPiece.PENALTY,
}
_BODY_PARTS = {"Left Foot": BodyPart.LEFT_FOOT, "Right Foot": BodyPart.RIGHT_FOOT, "Head": BodyPart.HEAD}
_SHOT_OUTCOMES = {
    "Goal": ShotOutcome.GOAL,
    "Saved": ShotOutcome.SAVED,
    "Saved to Post": ShotOutcome.SAVED,
    "Blocked": ShotOutcome.BLOCKED,
    "Post": ShotOutcome.POST,
    "Off T": ShotOutcome.OFF_TARGET,
    "Wayward": ShotOutcome.OFF_TARGET,
    # The keeper touched it, but it was going wide: not a shot on target.
    "Saved Off Target": ShotOutcome.OFF_TARGET,
}
_SENT_OFF = {"Red Card", "Second Yellow"}


def _name(record: dict[str, Any], key: str) -> str | None:
    return record.get(key, {}).get("name")


def _id(record: dict[str, Any], key: str) -> str | None:
    return str(record[key]["id"]) if key in record else None


def _seconds(record: dict[str, Any]) -> float:
    hours, minutes, seconds = record["timestamp"].split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _point(location: list[float] | None) -> tuple[float | None, float | None]:
    if location is None:
        return None, None
    return from_marks(location[0], location[1], _MARKS_X, _MARKS_Y)


def convert_event(record: dict[str, Any]) -> Event:
    """Convert one raw StatsBomb event; one source event always gives one schema event."""
    kind = record["type"]["name"]
    if kind == "Duel":
        event_type = _DUELS.get(_name(record["duel"], "type") if "duel" in record else None, EventType.OTHER)
    else:
        event_type = _TYPES.get(kind, EventType.OTHER)

    detail = record.get(kind.lower(), {})
    x, y = _point(record.get("location"))
    end_x, end_y = _point(detail.get("end_location"))
    event = {
        "event_id": record["id"],
        "type": event_type,
        "period": record["period"],
        "seconds": _seconds(record),
        "team_id": _id(record, "team"),
        "player_id": _id(record, "player"),
        "x": x,
        "y": y,
        "end_x": end_x,
        "end_y": end_y,
    }
    if event_type in (EventType.PASS, EventType.SHOT):
        event["set_piece"] = _SET_PIECES.get(_name(detail, "type"))
        if "body_part" in detail:
            event["body_part"] = _BODY_PARTS.get(_name(detail, "body_part"), BodyPart.OTHER)
    if event_type is EventType.PASS:
        event["completed"] = "outcome" not in detail
        event["related_player_id"] = _id(detail, "recipient")
    elif event_type is EventType.SHOT:
        event["shot_outcome"] = _SHOT_OUTCOMES.get(_name(detail, "outcome"), ShotOutcome.OTHER)
        event["provider_xg"] = detail.get("statsbomb_xg")
    elif event_type is EventType.SUBSTITUTION:
        event["related_player_id"] = _id(detail, "replacement")
    return Event(**event)


def _lineup_changes(records: list[dict[str, Any]]) -> Iterable[Change]:
    for record in records:
        kind = record["type"]["name"]
        at = (record["period"], _seconds(record), _id(record, "player"))
        if kind == "Substitution":
            yield Change(*at, on=False)
            yield Change(*at[:2], _id(record["substitution"], "replacement"), on=True)
        elif kind == "Player Off":
            yield Change(*at, on=False)
        elif kind == "Player On":
            yield Change(*at, on=True)
        elif kind in ("Bad Behaviour", "Foul Committed"):
            detail = record.get(kind.lower().replace(" ", "_"), {})
            if _name(detail, "card") in _SENT_OFF:
                yield Change(*at, on=False)


def _players(records: list[dict[str, Any]]) -> list[Player]:
    people: dict[str, tuple[str, str]] = {}
    starters = []
    period_seconds: dict[int, float] = {}
    for record in records:
        period = record["period"]
        period_seconds[period] = max(period_seconds.get(period, 0.0), _seconds(record))
        team_id = _id(record, "team")
        if record["type"]["name"] == "Starting XI":
            for entry in record["tactics"]["lineup"]:
                starters.append(_id(entry, "player"))
                people[starters[-1]] = (entry["player"]["name"], team_id)
        if "player" in record:
            people.setdefault(_id(record, "player"), (record["player"]["name"], team_id))
        if "substitution" in record:
            on = record["substitution"]["replacement"]
            people.setdefault(str(on["id"]), (on["name"], team_id))
    played = seconds_played(starters, _lineup_changes(records), period_seconds)
    return [
        Player(player_id=i, name=name, team_id=team_id, seconds_played=played.get(i, 0.0))
        for i, (name, team_id) in people.items()
    ]


def convert_match(records: list[dict[str, Any]], info: dict[str, Any]) -> Match:
    """Convert the raw events of a match and its entry in the StatsBomb matches file."""
    return Match(
        match_id=str(info["match_id"]),
        source="statsbomb",
        attribution=ATTRIBUTION,
        competition=info["competition"]["competition_name"],
        season=info["season"]["season_name"],
        match_date=date.fromisoformat(info["match_date"]),
        home=Team(team_id=str(info["home_team"]["home_team_id"]), name=info["home_team"]["home_team_name"]),
        away=Team(team_id=str(info["away_team"]["away_team_id"]), name=info["away_team"]["away_team_name"]),
        players=_players(records),
        events=[convert_event(record) for record in records],
        source_event_count=len(records),
    )


def competitions() -> list[dict[str, Any]]:
    return fetch_json(OPEN_DATA_PATHS["competitions"])


def matches(competition_id: int, season_id: int) -> list[dict[str, Any]]:
    url = OPEN_DATA_PATHS["matches"].format(competition_id=competition_id, season_id=season_id)
    return fetch_json(url)


def events_url(match_id: int) -> str:
    return OPEN_DATA_PATHS["events"].format(match_id=match_id)


def load(match_id: int, competition_id: int, season_id: int) -> Match:
    """Download one match of the open data and convert it."""
    info = next((m for m in matches(competition_id, season_id) if m["match_id"] == match_id), None)
    if info is None:
        raise LookupError(f"match {match_id} is not in competition {competition_id}, season {season_id}")
    return convert_match(fetch_json(events_url(match_id)), info)
