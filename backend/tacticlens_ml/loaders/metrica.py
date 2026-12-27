"""Metrica Sports sample data -> common schema.

Games 1 and 2 are CSV files, game 3 is JSON with an EPTS metadata file, which kloppy reads. The events
themselves are mapped here: kloppy leaves out the SET PIECE records and adds "ball out" events of its own,
so its event count differs from the source.
"""

import csv
import io
from collections import Counter
from collections.abc import Iterable
from typing import IO, Any, NamedTuple

import numpy as np
import pandas as pd
from kloppy.infra.serializers.tracking.metrica_epts.metadata import load_metadata
from kloppy.infra.serializers.tracking.metrica_epts.models import EPTSMetadata
from kloppy.infra.serializers.tracking.metrica_epts.reader import read_raw_data

from ..fetch import fetch_bytes, fetch_file, fetch_json
from ..pitch import LENGTH, WIDTH, clip, flip
from ..schema import BodyPart, Event, EventType, Match, Player, SetPiece, ShotOutcome, Team
from ..tracking import Tracking, flip_where

ATTRIBUTION = "Sample data by Metrica Sports (https://github.com/metrica-sports/sample-data)"
_BASE = "https://raw.githubusercontent.com/metrica-sports/sample-data/master/data"

_SET_PIECES = {
    "KICK OFF": SetPiece.KICK_OFF,
    "CORNER KICK": SetPiece.CORNER,
    "FREE KICK": SetPiece.FREE_KICK,
    "THROW IN": SetPiece.THROW_IN,
    "PENALTY": SetPiece.PENALTY,
}
_RECOVERIES = {
    "INTERCEPTION": EventType.INTERCEPTION,
    "SAVED": EventType.GOALKEEPER,
    "BLOCKED": EventType.BLOCK,
}
# A lost ball is a failed pass, unless one of these says that no pass was played.
_NOT_A_PASS = {"THEFT", "HAND BALL", "REFEREE HIT", "WOODWORK", "END HALF"}
_ON_THE_BALL = {"PASS", "CARRY", "RECOVERY", "BALL LOST", "BALL OUT", "SHOT"}
# Both players of a duel are recorded, up to half a second apart.
_DUEL_SECONDS = 0.5


class Record(NamedTuple):
    """One source event, the same for both file formats. Coordinates are shares of the pitch, y down."""

    team: str
    kind: str
    subtypes: frozenset[str]
    period: int
    time: float
    player: str | None
    receiver: str | None
    start: tuple[float, float] | None
    end: tuple[float, float] | None


def _shot_outcome(subtypes: frozenset[str]) -> ShotOutcome:
    for name, outcome in (
        ("GOAL", ShotOutcome.GOAL),
        ("SAVED", ShotOutcome.SAVED),
        ("BLOCKED", ShotOutcome.BLOCKED),
        ("WOODWORK", ShotOutcome.POST),
        ("OFF TARGET", ShotOutcome.OFF_TARGET),
    ):
        if name in subtypes:
            return outcome
    return ShotOutcome.OTHER


def _event_type(record: Record, defending: bool) -> EventType:
    kind, subtypes = record.kind, record.subtypes
    if kind in ("BALL LOST", "BALL OUT"):
        if "GOAL" in subtypes:
            return EventType.OWN_GOAL
        if "CLEARANCE" in subtypes:
            return EventType.CLEARANCE
        return EventType.BALL_LOST if subtypes & _NOT_A_PASS else EventType.PASS
    if kind == "RECOVERY":
        return next((t for name, t in _RECOVERIES.items() if name in subtypes), EventType.RECOVERY)
    if kind == "CHALLENGE":
        if "FAULT" in subtypes:
            # The loser of a "fault" duel committed the foul; the winner gets the free kick.
            return EventType.FOUL if "LOST" in subtypes else EventType.OTHER
        if "AERIAL" in subtypes:
            return EventType.AERIAL
        if not defending:
            return EventType.DRIBBLE if "DRIBBLE" in subtypes else EventType.OTHER
        return EventType.TACKLE if "TACKLE" in subtypes else EventType.CHALLENGE
    simple = {
        "PASS": EventType.PASS,
        "SHOT": EventType.SHOT,
        "CARRY": EventType.CARRY,
        "CARD": EventType.CARD,
    }
    return simple.get(kind, EventType.OTHER)


def _attacks_right(records: Iterable[Record]) -> dict[tuple[str, int], bool]:
    """Direction of play per team and period, from where the shots and goal kicks were taken.

    The files do not say it. The teams change ends, so the votes of all periods count for each period.
    """
    votes: Counter[str] = Counter()
    keys = set()
    for r in records:
        keys.add((r.team, r.period))
        if r.start is None:
            continue
        right = 1 if r.start[0] > 0.5 else -1
        change = 1 if r.period % 2 else -1
        if r.kind == "SHOT":
            votes[r.team] += right * change
        elif "GOAL KICK" in r.subtypes:
            votes[r.team] -= right * change
    teams = sorted({team for team, _ in keys})
    if len(teams) != 2:
        raise ValueError(f"expected two teams, found {teams}")
    lead = votes[teams[0]] - votes[teams[1]]
    if lead == 0:
        raise ValueError("cannot tell the direction of play: no shots or goal kicks")
    first_half = {teams[0]: lead > 0, teams[1]: lead < 0}
    return {(team, period): first_half[team] == bool(period % 2) for team, period in keys}


def _period_starts(records: Iterable[Record]) -> dict[int, float]:
    starts: dict[int, float] = {}
    for r in records:
        starts[r.period] = min(starts.get(r.period, r.time), r.time)
    return starts


def convert_records(records: list[Record], team_ids: dict[str, str]) -> list[Event]:
    """Map every record to one event. `team_ids` gives the schema id of each source team."""
    attacks_right = _attacks_right(records)
    period_start = _period_starts(records)

    def point(r: Record, share: tuple[float, float] | None) -> tuple[float | None, float | None]:
        if share is None:
            return None, None
        x, y = clip(share[0] * LENGTH, share[1] * WIDTH)
        return (x, y) if attacks_right[r.team, r.period] else flip(x, y)

    events = []
    on_ball: list[tuple[float, str]] = []
    pending: tuple[str, SetPiece] | None = None
    for number, r in enumerate(records, 1):
        in_possession = next((t for time, t in reversed(on_ball) if time < r.time - _DUEL_SECONDS), None)
        event_type = _event_type(r, defending=in_possession is not None and in_possession != r.team)
        if r.kind in _ON_THE_BALL:
            on_ball.append((r.time, r.team))
        (x, y), (end_x, end_y) = point(r, r.start), point(r, r.end)
        event: dict[str, Any] = {
            "event_id": str(number),
            "type": event_type,
            "period": r.period,
            "seconds": r.time - period_start[r.period],
            "team_id": team_ids[r.team],
            "player_id": r.player,
            "related_player_id": r.receiver,
            "x": x,
            "y": y,
            "end_x": end_x,
            "end_y": end_y,
        }
        if event_type in (EventType.PASS, EventType.SHOT):
            event["body_part"] = BodyPart.HEAD if "HEAD" in r.subtypes else BodyPart.FOOT
            if pending and pending[0] == r.team:
                event["set_piece"] = pending[1]
            elif "GOAL KICK" in r.subtypes:
                event["set_piece"] = SetPiece.GOAL_KICK
        if event_type is EventType.PASS:
            event["completed"] = r.kind == "PASS" and "OFFSIDE" not in r.subtypes
        elif event_type is EventType.SHOT:
            event["shot_outcome"] = _shot_outcome(r.subtypes)
        events.append(Event(**event))

        # A SET PIECE record announces the pass or shot that follows it.
        if r.kind == "SET PIECE":
            kind = next((s for name, s in _SET_PIECES.items() if name in r.subtypes), None)
            pending = (r.team, kind) if kind else None
        elif r.kind in _ON_THE_BALL:
            pending = None
    return events


def _csv_point(row: dict[str, str], side: str) -> tuple[float, float] | None:
    x, y = float(row[f"{side} X"]), float(row[f"{side} Y"])
    return None if x != x or y != y else (x, y)


def read_csv(text: str) -> list[Record]:
    """Records of a RawEventsData.csv file."""
    records = []
    for row in csv.DictReader(io.StringIO(text)):
        subtypes = row["Subtype"].split("-") if row["Subtype"] else []
        records.append(
            Record(
                team=row["Team"],
                kind=row["Type"],
                subtypes=frozenset(subtypes),
                period=int(row["Period"]),
                time=float(row["Start Time [s]"]),
                player=row["From"] or None,
                receiver=row["To"] or None,
                start=_csv_point(row, "Start"),
                end=_csv_point(row, "End"),
            )
        )
    return records


def read_json(content: dict[str, Any]) -> list[Record]:
    """Records of an events.json file."""

    def point(place: dict[str, Any]) -> tuple[float, float] | None:
        return None if place["x"] is None or place["y"] is None else (place["x"], place["y"])

    records = []
    for raw in content["data"]:
        subtypes = raw["subtypes"] or []
        subtypes = subtypes if isinstance(subtypes, list) else [subtypes]
        records.append(
            Record(
                team=raw["team"]["id"],
                kind=raw["type"]["name"],
                subtypes=frozenset(s["name"] for s in subtypes),
                period=raw["period"],
                time=raw["start"]["time"],
                player=raw["from"]["id"] if raw["from"] else None,
                receiver=raw["to"]["id"] if raw["to"] else None,
                start=point(raw["start"]),
                end=point(raw["end"]),
            )
        )
    return records


def _match(game: int, records: list[Record], home: Team, away: Team, names: dict[str, str]) -> Match:
    events = convert_records(records, {t.team_id: t.team_id for t in (home, away)})
    team_of = {e.player_id: e.team_id for e in events if e.player_id is not None}
    return Match(
        match_id=f"metrica-{game}",
        source="metrica",
        attribution=ATTRIBUTION,
        competition="Metrica sample data",
        home=home,
        away=away,
        # The event files have no line-ups or substitutions, so the minutes stay unknown.
        players=[Player(player_id=p, name=names.get(p, p), team_id=t) for p, t in sorted(team_of.items())],
        events=events,
        source_event_count=len(records),
        has_tracking=True,
    )


def _url(game: int, name: str) -> str:
    if game not in (1, 2, 3):
        raise LookupError("Metrica Sports has sample games 1, 2 and 3")
    return f"{_BASE}/Sample_Game_{game}/Sample_Game_{game}_{name}"


def _load_records(game: int) -> list[Record]:
    if game == 3:
        return read_json(fetch_json(_url(3, "events.json")))
    return read_csv(fetch_bytes(_url(game, "RawEventsData.csv")).decode())


def _load_metadata() -> EPTSMetadata:
    return load_metadata(io.BytesIO(fetch_bytes(_url(3, "metadata.xml"))))


def load(game: int) -> Match:
    """Download sample game 1, 2 or 3 and convert it."""
    records = _load_records(game)
    if game != 3:
        return _match(game, records, Team(team_id="Home", name="Home"), Team(team_id="Away", name="Away"), {})
    metadata = _load_metadata()
    home, away = (Team(team_id=t.team_id, name=t.name) for t in metadata.teams)
    names = {p.player_id: p.name for t in metadata.teams for p in t.players}
    return _match(3, records, home, away, names)


def read_tracking_csv(file: IO[bytes]) -> pd.DataFrame:
    """One team of games 1 and 2: period, time, and x and y of its players and the ball."""
    names = [file.readline().decode() for _ in range(3)][2].strip().split(",")
    # Only the x column of a player has a name; the y column follows it.
    objects = [name for name in names[3:] if name]
    columns = ["period", "frame", "time", *((name, axis) for name in objects for axis in "xy")]
    table = pd.read_csv(file, header=None, names=range(len(columns)))
    table.columns = pd.Index(columns, tupleize_cols=False)
    return table


def read_tracking_epts(file: IO[bytes], metadata: EPTSMetadata) -> pd.DataFrame:
    """The same table for game 3; the players in the columns of its file change with every substitution."""
    players = [p.player_id for t in metadata.teams for p in t.players]
    keys = {"ball_x": ("Ball", "x"), "ball_y": ("Ball", "y")}
    keys |= {f"player_{p}_{axis}": (p, axis) for p in players for axis in "xy"}
    ends = [(p.id, p.end_timestamp.total_seconds()) for p in metadata.periods]
    rows = []
    for raw in read_raw_data(file, metadata):
        time = raw["frame_id"] / metadata.frame_rate
        period = next((number for number, end in ends if time <= end), ends[-1][0])
        rows.append({"period": period, "time": time, **{keys[k]: v for k, v in raw.items() if k in keys}})
    table = pd.DataFrame.from_records(rows)
    table.columns = pd.Index(list(table.columns), tupleize_cols=False)
    return table


def convert_tracking(game: int, table: pd.DataFrame, records: list[Record], home: str) -> Tracking:
    """Metres, the view of the home team, the clock of the events. Frames before a kick-off are left out."""
    starts, attacks_right = _period_starts(records), _attacks_right(records)
    period = table["period"].to_numpy(int)
    seconds = table["time"].to_numpy(float) - pd.Series(period).map(starts).to_numpy(float)
    keep = seconds >= 0  # also false for a period without events
    period, seconds, table = period[keep], seconds[keep], table[keep]
    turn = np.array([not attacks_right[home, p] for p in period], dtype=bool)

    def points(name: str) -> np.ndarray:
        share = np.column_stack([table[name, "x"], table[name, "y"]]).astype(float)
        return flip_where(share * (LENGTH, WIDTH), turn)

    names = sorted({c[0] for c in table.columns if isinstance(c, tuple)} - {"Ball"})
    played = {name: xy for name in names if not np.isnan(xy := points(name)).all()}
    return Tracking(
        match_id=f"metrica-{game}",
        attribution=ATTRIBUTION,
        player_ids=tuple(played),
        period=period,
        seconds=seconds,
        ball=points("Ball"),
        players=np.stack(list(played.values()), axis=1),
    )


def load_tracking(game: int) -> Tracking:
    """Download the tracking data of sample game 1, 2 or 3 and convert them."""
    records = _load_records(game)
    if game == 3:
        metadata = _load_metadata()
        with fetch_file(_url(3, "tracking.txt")) as file:
            return convert_tracking(3, read_tracking_epts(file, metadata), records, metadata.teams[0].team_id)
    tables = []
    for side in ("Home", "Away"):
        with fetch_file(_url(game, f"RawTrackingData_{side}_Team.csv")) as file:
            tables.append(read_tracking_csv(file))
    home, away = tables
    if not home["frame"].equals(away["frame"]):
        raise ValueError("the files of the two teams have different frames")
    # Both files have the ball.
    away = away[[c for c in away.columns if isinstance(c, tuple) and c[0] != "Ball"]]
    return convert_tracking(game, pd.concat([home, away], axis=1), records, "Home")
