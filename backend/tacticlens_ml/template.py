"""The CSV/JSON template for matches that users upload, and its validation.

One row (CSV) or object (JSON) is one event. Coordinates are in metres on a 105 x 68 pitch, and the
acting team always attacks towards x = 105 with y = 0 on its left.
`seconds` counts from the start of the period.
"""

import csv
import io
import json
import math
from collections.abc import Iterator
from datetime import date
from typing import Any, NamedTuple

from pydantic import BaseModel

from .pitch import LENGTH, WIDTH
from .playing_time import Change, seconds_played
from .schema import BodyPart, Event, EventType, Match, Player, SetPiece, ShotOutcome, Team

MAX_BYTES = 50 * 1024 * 1024
MAX_ISSUES = 100

REQUIRED = ("type", "period", "seconds", "team", "player", "x", "y")
OPTIONAL = ("end_x", "end_y", "completed", "set_piece", "body_part", "shot_outcome", "related_player")
COLUMNS = REQUIRED + OPTIONAL

_NUMBERS = {"seconds": 7200.0, "x": LENGTH, "y": WIDTH, "end_x": LENGTH, "end_y": WIDTH}
_CHOICES = {
    "type": EventType,
    "set_piece": SetPiece,
    "body_part": BodyPart,
    "shot_outcome": ShotOutcome,
}
_BOOLEANS = {"true": True, "1": True, "yes": True, "false": False, "0": False, "no": False}
_TEXT_LIMIT = 100

_EXAMPLES = (
    (
        "pass",
        1,
        0.0,
        "Home FC",
        "Player 10",
        52.5,
        34,
        45.0,
        30.0,
        "true",
        "kick_off",
        "right_foot",
        "",
        "Player 6",
    ),
    ("tackle", 1, 12.4, "Away FC", "Player 4", 60.0, 38.0, "", "", "", "", "", "", ""),
    ("shot", 1, 31.8, "Home FC", "Player 9", 94.0, 36.5, "", "", "", "", "right_foot", "saved", ""),
    ("substitution", 2, 900, "Home FC", "Player 9", "", "", "", "", "", "", "", "", "Player 18"),
)


class Issue(BaseModel):
    """One problem in an upload. `row` is the line of a CSV file or the number of a JSON event, from 1."""

    row: int | None
    field: str | None
    message: str

    def __str__(self) -> str:
        place = [f"row {self.row}"] if self.row is not None else []
        place += [f"field '{self.field}'"] if self.field else []
        return f"{', '.join(place)}: {self.message}" if place else self.message


class UploadError(ValueError):
    """The upload was rejected. `issues` holds the first problems, at most MAX_ISSUES."""

    def __init__(self, issues: list[Issue]):
        self.issues = issues
        super().__init__("; ".join(map(str, issues[:5])))


class MatchInfo(BaseModel):
    """What the user fills in about the match; the team names must be the ones in the file."""

    match_id: str
    home: str
    away: str
    match_date: date | None = None
    competition: str | None = None
    season: str | None = None


class _Row(NamedTuple):
    number: int
    values: dict[str, Any]


def template_csv() -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    writer.writerows(_EXAMPLES)
    return out.getvalue()


def template_json() -> str:
    events = []
    for example in _EXAMPLES:
        event = {k: v for k, v in zip(COLUMNS, example, strict=True) if v != ""}
        if "completed" in event:
            event["completed"] = event["completed"] == "true"
        events.append(event)
    return json.dumps({"events": events}, indent=2)


def _reject(message: str, row: int | None = None, field: str | None = None) -> UploadError:
    return UploadError([Issue(row=row, field=field, message=message)])


def _decode(data: bytes) -> str:
    if len(data) > MAX_BYTES:
        raise _reject(f"the file is larger than {MAX_BYTES // 1024**2} MB")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _reject("the file is not UTF-8 text") from None
    if not text.strip():
        raise _reject("the file is empty")
    return text


def _check_columns(columns: list[str], row: int) -> None:
    issues = [
        Issue(row=row, field=name, message="required column is missing")
        for name in REQUIRED
        if name not in columns
    ]
    issues += [
        Issue(row=row, field=name, message="unknown column") for name in columns if name not in COLUMNS
    ]
    issues += [
        Issue(row=row, field=name, message="column appears twice")
        for name in sorted({c for c in columns if columns.count(c) > 1})
    ]
    if issues:
        raise UploadError(issues[:MAX_ISSUES])


def _csv_rows(text: str) -> Iterator[_Row]:
    # Excel writes semicolons, and commas in numbers, in countries such as Turkey.
    first_line = text.lstrip().split("\n", 1)[0]
    semicolon = ";" in first_line and "," not in first_line
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=";" if semicolon else ",", strict=True)
    try:
        header = [name.strip().lower() for name in next(reader)]
        _check_columns(header, reader.line_num)
        for cells in reader:
            if not any(cell.strip() for cell in cells):
                continue
            if len(cells) != len(header):
                raise _reject(f"{len(cells)} cells, the header has {len(header)}", reader.line_num)
            values = {name: cell.strip() for name, cell in zip(header, cells, strict=True)}
            if semicolon:
                values.update({n: values[n].replace(",", ".") for n in _NUMBERS if n in values})
            yield _Row(reader.line_num, values)
    except csv.Error as error:
        raise _reject(f"not a valid CSV file: {error}", reader.line_num) from None


def _json_rows(text: str) -> Iterator[_Row]:
    try:
        content = json.loads(text)
    except json.JSONDecodeError as error:
        raise _reject(f"not valid JSON: {error.msg}", error.lineno) from None
    except (RecursionError, ValueError):
        raise _reject("not valid JSON") from None
    events = content.get("events") if isinstance(content, dict) else content
    if not isinstance(events, list):
        raise _reject("expected a list of events, or an object with the list 'events'", field="events")
    for number, values in enumerate(events, 1):
        if not isinstance(values, dict):
            raise _reject("an event must be an object", number)
        # A key that is absent from one event is an empty value; `_Reader` reports it when it is needed.
        if unknown := [name for name in values if name not in COLUMNS]:
            raise UploadError(
                [Issue(row=number, field=n[:_TEXT_LIMIT], message="unknown field") for n in unknown][
                    :MAX_ISSUES
                ]
            )
        if missing := [name for name in REQUIRED if name not in values and name not in ("x", "y")]:
            raise UploadError(
                [Issue(row=number, field=n, message="required field is missing") for n in missing]
            )
        yield _Row(number, values)


class _Reader:
    """Turns the values of one row into typed values and collects what is wrong with them."""

    def __init__(self, row: _Row, issues: list[Issue]):
        self.row, self.issues = row, issues

    def fail(self, field: str, message: str) -> None:
        self.issues.append(Issue(row=self.row.number, field=field, message=message))

    def raw(self, field: str) -> Any:
        value = self.row.values.get(field)
        return None if value == "" else value

    def text(self, field: str) -> str | None:
        value = self.raw(field)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, str | int):
            return self.fail(field, "must be text")
        value = str(value).strip()
        if len(value) > _TEXT_LIMIT:
            return self.fail(field, f"longer than {_TEXT_LIMIT} characters")
        return value or None

    def number(self, field: str) -> float | None:
        value = self.raw(field)
        if value is None:
            return None
        try:
            if isinstance(value, bool):
                raise ValueError
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return self.fail(field, f"{str(value)[:30]!r} is not a number")
        if not math.isfinite(number) or not 0 <= number <= _NUMBERS[field]:
            return self.fail(field, f"{str(value)[:30]} is outside 0 to {_NUMBERS[field]:g}")
        return number

    def period(self) -> int | None:
        value = self.raw("period")
        if isinstance(value, bool) or str(value).strip() not in {"1", "2", "3", "4", "5"}:
            return self.fail("period", "must be 1, 2, 3, 4 (extra time) or 5 (penalty shootout)")
        return int(value)

    def choice(self, field: str) -> Any:
        value = self.text(field)
        if value is None:
            return None
        try:
            return _CHOICES[field](value.lower())
        except ValueError:
            allowed = ", ".join(_CHOICES[field])
            return self.fail(field, f"{value[:30]!r} is not allowed; use one of: {allowed}")

    def boolean(self, field: str) -> bool | None:
        value = self.raw(field)
        if value is None or isinstance(value, bool):
            return value
        if str(value).strip().lower() not in _BOOLEANS:
            return self.fail(field, f"{str(value)[:30]!r} is not true or false")
        return _BOOLEANS[str(value).strip().lower()]

    def require(self, field: str, value: Any, why: str = "") -> None:
        """Report an empty value, unless a problem with the same field is already reported."""
        reported = any(i.row == self.row.number and i.field == field for i in self.issues[-len(COLUMNS) :])
        if value is None and not reported:
            self.fail(field, f"must not be empty{why}")


def _event(row: _Row, team_ids: dict[str, str], issues: list[Issue]) -> Event | None:
    """The event of one row, or None when the row has problems."""
    before = len(issues)
    reader = _Reader(row, issues)
    event_type, team, player = reader.choice("type"), reader.text("team"), reader.text("player")
    values = {
        "period": reader.period(),
        **{field: reader.number(field) for field in _NUMBERS},
        **{field: reader.choice(field) for field in ("set_piece", "body_part", "shot_outcome")},
        "completed": reader.boolean("completed"),
    }
    related = reader.text("related_player")
    for field, value in (("type", event_type), ("seconds", values["seconds"]), ("team", team)):
        reader.require(field, value)
    if team is not None and team not in team_ids:
        reader.fail("team", f"{team[:30]!r} is not a team of this match: {', '.join(team_ids)}")
    for first, second in (("x", "y"), ("end_x", "end_y")):
        if (values[first] is None) != (values[second] is None):
            reader.require(
                first if values[first] is None else second, None, f" when '{first}'/'{second}' is used"
            )
    if event_type is EventType.PASS:
        reader.require("completed", values["completed"], " for a pass")
    elif event_type is EventType.SHOT:
        reader.require("shot_outcome", values["shot_outcome"], " for a shot")
    elif event_type is EventType.SUBSTITUTION:
        reader.require("player", player, " for a substitution (the player going off)")
        reader.require("related_player", related, " for a substitution (the player coming on)")
    if len(issues) > before:
        return None
    team_id = team_ids[team]
    return Event(
        event_id=str(row.number),
        type=event_type,
        team_id=team_id,
        player_id=f"{team_id}/{player}" if player else None,
        related_player_id=f"{team_id}/{related}" if related else None,
        **values,
    )


def _players(events: list[Event]) -> list[Player]:
    """Everyone named in the file. Minutes are only known when the file has the substitutions."""
    teams: dict[str, str] = {}
    changes, lengths = [], {}
    for event in events:
        lengths[event.period] = max(lengths.get(event.period, 0.0), event.seconds)
        for player_id in (event.player_id, event.related_player_id):
            if player_id is not None:
                teams.setdefault(player_id, event.team_id)
        if event.type is EventType.SUBSTITUTION:
            changes.append(Change(event.period, event.seconds, event.player_id, on=False))
            changes.append(Change(event.period, event.seconds, event.related_player_id, on=True))
    came_on = {c.player_id for c in changes if c.on}
    played = seconds_played([p for p in teams if p not in came_on], changes, lengths) if changes else {}
    return [
        Player(player_id=p, name=p.split("/", 1)[1], team_id=t, seconds_played=played.get(p))
        for p, t in teams.items()
    ]


def read_upload(data: bytes, file_name: str, info: MatchInfo) -> Match:
    """Validate an uploaded .csv or .json file and convert it. Raises UploadError with every problem found."""
    kind = file_name.lower().rsplit(".", 1)[-1]
    if kind not in ("csv", "json"):
        raise _reject("only .csv and .json files are accepted")
    if info.home == info.away:
        raise _reject("the two teams have the same name", field="team")
    team_ids = {info.home: "home", info.away: "away"}
    text = _decode(data)
    events: list[Event] = []
    issues: list[Issue] = []
    count = 0
    for row in _csv_rows(text) if kind == "csv" else _json_rows(text):
        count += 1
        event = _event(row, team_ids, issues)
        if event is not None:
            events.append(event)
        if len(issues) >= MAX_ISSUES:
            break
    if issues:
        raise UploadError(issues[:MAX_ISSUES])
    if not events:
        raise _reject("the file has no events")
    return Match(
        match_id=info.match_id,
        source="upload",
        attribution="Uploaded by the user",
        competition=info.competition,
        season=info.season,
        match_date=info.match_date,
        home=Team(team_id="home", name=info.home),
        away=Team(team_id="away", name=info.away),
        players=_players(events),
        events=events,
        source_event_count=count,
    )
