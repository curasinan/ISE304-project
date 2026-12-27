"""IDSSE / DFL open data (Bassek et al., 2025) -> common schema.

kloppy knows the file locations and reads the line-ups. The events are mapped here: kloppy skips the
final whistles, adds "ball out" events of its own and has no foul or tackle positions, so its events
can neither be counted against the source nor be used for PPDA.
"""

from bisect import bisect_right
from collections.abc import Iterator
from datetime import datetime
from typing import IO, Any, NamedTuple

import numpy as np
from kloppy._providers.sportec import get_IDSSE_url
from kloppy.infra.serializers.event.sportec.deserializer import sportec_metadata_from_xml_elm
from lxml import etree, objectify

from ..fetch import fetch_bytes, fetch_file
from ..pitch import LENGTH, WIDTH, clip, flip
from ..playing_time import Change, seconds_played
from ..schema import BodyPart, Event, EventType, Match, Player, SetPiece, ShotOutcome, Team
from ..tracking import Tracking, flip_where

ATTRIBUTION = (
    "Bassek, M., Rein, R., Weber, H. et al. An integrated dataset of spatiotemporal and event data in "
    "elite soccer. Sci Data 12, 195 (2025), CC BY 4.0"
)
MATCHES = ("J03WMX", "J03WN1", "J03WPY", "J03WOH", "J03WQQ", "J03WOY", "J03WR9")

_PERIODS = {"firstHalf": 1, "secondHalf": 2, "firstHalfExtra": 3, "secondHalfExtra": 4}
_SET_PIECES = {
    "KickOff": SetPiece.KICK_OFF,
    "GoalKick": SetPiece.GOAL_KICK,
    "CornerKick": SetPiece.CORNER,
    "FreeKick": SetPiece.FREE_KICK,
    "ThrowIn": SetPiece.THROW_IN,
    "Penalty": SetPiece.PENALTY,
}
_SHOT_OUTCOMES = {
    "SuccessfulShot": ShotOutcome.GOAL,
    "SavedShot": ShotOutcome.SAVED,
    "BlockedShot": ShotOutcome.BLOCKED,
    "ShotWoodWork": ShotOutcome.POST,
    "ShotWide": ShotOutcome.OFF_TARGET,
}
_BODY_PARTS = {"leftLeg": BodyPart.LEFT_FOOT, "rightLeg": BodyPart.RIGHT_FOOT, "head": BodyPart.HEAD}
_COMPLETED = {"successfullyCompleted", "successful"}
_CLAIMS = {"InterceptedBall": EventType.INTERCEPTION, "Block": EventType.BLOCK}
_SENT_OFF = {"red", "yellowRed"}
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True)
# A foul has no position of its own; the duel it ended is recorded just before it.
_FOUL_SECONDS = 2.0
_FRAME_RATE = 25


class _Record(NamedTuple):
    event_id: str
    time: datetime
    tags: tuple[str, ...]
    attributes: dict[str, str]  # of all levels; the outer level wins
    place: dict[str, str]


class _Period(NamedTuple):
    number: int
    start: datetime
    team_left: str


def _records(root: etree._Element) -> list[_Record]:
    """All events in the order of play. A `Delete` is an event that the provider withdrew."""
    records = []
    for event in root.iterchildren("Event"):
        tags, attributes, node = [], {}, event
        while len(node):
            node = node[0]
            tags.append(node.tag)
            attributes = {**node.attrib, **attributes}
        time = datetime.fromisoformat(event.get("EventTime"))
        records.append(_Record(event.get("EventId"), time, tuple(tags), attributes, dict(event.attrib)))
    return sorted(records, key=lambda r: r.time)


def _periods(records: list[_Record]) -> list[_Period]:
    return [
        _Period(_PERIODS[r.attributes["GameSection"]], r.time, r.attributes["TeamLeft"])
        for r in records
        if r.tags[0] == "KickOff" and "GameSection" in r.attributes
    ]


def _place(record: _Record, *names: str) -> tuple[float, float] | None:
    """The first of the named positions that the event has, seen by the team that attacks to the right.

    In the files y grows from the right touchline of that team.
    """
    for name in names:
        if f"X-{name}" in record.place:
            return clip(float(record.place[f"X-{name}"]), WIDTH - float(record.place[f"Y-{name}"]))
    return None


def _duel(attributes: dict[str, str]) -> dict[str, Any]:
    """A duel counts for the player without the ball: a tackle when won, a challenge when lost."""
    won = attributes.get("WinnerRole") == "withoutBallControl"
    side = "Winner" if won else "Loser"
    if attributes.get("WinnerResult") == "fouled":
        event_type = EventType.OTHER  # the Foul event that follows is the one that counts
    elif attributes.get("Type") == "air":
        event_type = EventType.AERIAL
    else:
        event_type = EventType.TACKLE if won else EventType.CHALLENGE
    return {"type": event_type, "team": attributes.get(f"{side}Team"), "player": attributes.get(side)}


def _describe(record: _Record) -> dict[str, Any]:
    """Type, team, player and the fields that depend on the type."""
    tags, a = record.tags, record.attributes
    who = {"team": a.get("Team"), "player": a.get("Player")}
    set_piece = _SET_PIECES.get(tags[0])
    if "ShotAtGoal" in tags:
        return {
            **who,
            "type": EventType.SHOT,
            "set_piece": set_piece,
            "shot_outcome": _SHOT_OUTCOMES.get(tags[-1], ShotOutcome.OTHER),
            "body_part": _BODY_PARTS.get(a.get("TypeOfShot"), BodyPart.OTHER),
            "provider_xg": float(a["xG"]) if "xG" in a else None,
        }
    if "Play" in tags:
        completed = a.get("Evaluation") in _COMPLETED
        receiver = a.get("Recipient") if completed else None
        return {**who, "type": EventType.PASS, "set_piece": set_piece, "completed": completed,
                "related_player_id": receiver}  # fmt: skip
    match tags[0]:
        case "TacklingGame":
            return _duel(a)
        case "Foul":
            return {"type": EventType.FOUL, "team": a.get("TeamFouler"), "player": a.get("Fouler")}
        case "Substitution":
            return {"type": EventType.SUBSTITUTION, "team": a["Team"], "player": a["PlayerOut"],
                    "related_player_id": a["PlayerIn"]}  # fmt: skip
        case "BallClaiming":
            return {**who, "type": _CLAIMS.get(a.get("Type"), EventType.RECOVERY)}
        case "OwnGoal":
            return {**who, "type": EventType.OWN_GOAL}
        case "Caution":
            return {**who, "type": EventType.CARD}
    return {**who, "type": EventType.OTHER}


def _foul_place(records: list[_Record], index: int) -> tuple[float, float] | None:
    foul = records[index]
    for r in reversed(records[max(0, index - 10) : index]):
        if (foul.time - r.time).total_seconds() > _FOUL_SECONDS:
            break
        a = r.attributes
        fouler = foul.attributes.get("Fouler")
        if a.get("WinnerResult") == "fouled" and fouler in (a.get("Loser"), a.get("Winner")):
            return _place(r, "Position")
    return None


def _pass_end(records: list[_Record], index: int, receiver: str | None) -> tuple[float, float] | None:
    """Where the receiver got the ball: the files only have the place where each action started."""
    if receiver is None:
        return None
    for r in records[index + 1 : index + 6]:
        a = r.attributes
        if receiver in (a.get("Player"), a.get("Winner"), a.get("Loser")):
            return _place(r, "Source-Position", "Position")
    return None


def convert_match(event_xml: bytes, meta_xml: bytes) -> Match:
    """Convert the event file and the match information file of one match."""
    root = etree.fromstring(event_xml, _PARSER)
    meta = objectify.fromstring(meta_xml)
    general = meta.MatchInformation.General.attrib
    home, away = sportec_metadata_from_xml_elm(meta).teams
    records = _records(root)
    periods = _periods(records)
    starts = [p.start for p in periods]

    events, changes = [], []
    lengths: dict[int, float] = {}
    for index, record in enumerate(records):
        period = periods[max(bisect_right(starts, record.time) - 1, 0)]
        seconds = max((record.time - period.start).total_seconds(), 0.0)
        fields = _describe(record)
        team, player = fields.pop("team"), fields.pop("player")
        if fields["type"] is EventType.SHOT:
            start, end = _place(record, "PositionFromTracking", "Position"), None
        elif fields["type"] is EventType.FOUL:
            start, end = _foul_place(records, index), None
        else:
            start, end = _place(record, "Position"), None
        if fields["type"] is EventType.PASS:
            end = _pass_end(records, index, fields["related_player_id"])
        if team is None:
            # Nobody's point of view: a position without a team would have no meaning.
            start = end = None
        elif team != period.team_left:
            start, end = (flip(*p) if p else None for p in (start, end))
        (x, y), (end_x, end_y) = start or (None, None), end or (None, None)
        events.append(
            Event(
                event_id=record.event_id,
                period=period.number,
                seconds=seconds,
                team_id=team,
                player_id=player,
                x=x,
                y=y,
                end_x=end_x,
                end_y=end_y,
                **fields,
            )
        )
        if record.tags[0] == "FinalWhistle":
            lengths[period.number] = seconds
        elif fields["type"] is EventType.SUBSTITUTION:
            changes.append(Change(period.number, seconds, player, on=False))
            changes.append(Change(period.number, seconds, fields["related_player_id"], on=True))
        elif record.tags[0] == "Caution" and record.attributes.get("CardColor") in _SENT_OFF:
            changes.append(Change(period.number, seconds, player, on=False))

    squad = [p for team in (home, away) for p in team.players]
    played = seconds_played([p.player_id for p in squad if p.starting], changes, lengths)
    return Match(
        match_id=general["MatchId"],
        source="idsse",
        attribution=ATTRIBUTION,
        competition=general["CompetitionName"],
        season=general["Season"],
        match_date=datetime.fromisoformat(general["KickoffTime"]).date(),
        home=Team(team_id=home.team_id, name=home.name),
        away=Team(team_id=away.team_id, name=away.name),
        players=[
            Player(
                player_id=p.player_id,
                name=p.name,
                team_id=p.team.team_id,
                seconds_played=played.get(p.player_id, 0.0),
            )
            for p in squad
        ],
        events=events,
        source_event_count=sum(1 for _ in root.iterchildren("Event")),
        has_tracking=True,
    )


def load(match_id: str) -> Match:
    """Download one of MATCHES and convert it."""
    return convert_match(
        fetch_bytes(get_IDSSE_url(match_id, "event")), fetch_bytes(get_IDSSE_url(match_id, "meta"))
    )


class _Track(NamedTuple):
    """One player or the ball in one period: frame numbers and the place in each of them."""

    object_id: str
    period: int
    first_time: datetime
    numbers: np.ndarray
    places: np.ndarray


def _tracks(file: IO[bytes]) -> Iterator[_Track]:
    """Read the position file piece by piece; it has several million frames of single players."""
    numbers: list[int] = []
    places: list[tuple[float, float]] = []
    first_time = None
    parser = etree.iterparse(file, tag=("Frame", "FrameSet"), resolve_entities=False, no_network=True)
    for _, node in parser:
        if node.tag == "Frame":
            if first_time is None:
                first_time = datetime.fromisoformat(node.get("T"))
            numbers.append(int(node.get("N")))
            places.append((float(node.get("X")), float(node.get("Y"))))
        else:
            is_ball = node.get("TeamId").upper() == "BALL"
            if numbers and node.get("TeamId") != "referee":
                yield _Track(
                    "ball" if is_ball else node.get("PersonId"),
                    _PERIODS[node.get("GameSection")],
                    first_time,
                    np.array(numbers),
                    np.array(places),
                )
            numbers, places, first_time = [], [], None
        node.clear()
        while node.getprevious() is not None:
            del node.getparent()[0]


def convert_tracking(positions: IO[bytes], event_xml: bytes, meta_xml: bytes) -> Tracking:
    """Metres, the view of the home team, the clock of the events. Frames before a kick-off are left out."""
    general = objectify.fromstring(meta_xml).MatchInformation.General.attrib
    home = sportec_metadata_from_xml_elm(objectify.fromstring(meta_xml)).teams[0].team_id
    periods = _periods(_records(etree.fromstring(event_xml, _PARSER)))
    tracks = list(_tracks(positions))
    player_ids = tuple(sorted({t.object_id for t in tracks} - {"ball"}))
    column = {player_id: i for i, player_id in enumerate(player_ids)}

    parts = []
    for period in periods:
        own = [t for t in tracks if t.period == period.number]
        if not own:
            continue
        first, last = min(t.numbers[0] for t in own), max(t.numbers[-1] for t in own)
        size = last - first + 1
        ball, players = np.full((size, 2), np.nan), np.full((size, len(player_ids), 2), np.nan)
        for t in own:
            target = ball if t.object_id == "ball" else players[:, column[t.object_id]]
            target[t.numbers - first] = t.places
        start = (own[0].first_time - period.start).total_seconds()
        seconds = start + (np.arange(size) + first - own[0].numbers[0]) / _FRAME_RATE
        # The origin is the centre spot, and y grows towards the left of the team that attacks to the right.
        turn = np.full(size, period.team_left != home)
        ball, players = (
            flip_where(p * (1, -1) + (LENGTH / 2, WIDTH / 2), turn)[seconds >= 0] for p in (ball, players)
        )
        seconds = seconds[seconds >= 0]
        parts.append((np.full(len(seconds), period.number), seconds, ball, players))
    if not parts:
        raise ValueError("the position file has no frames")
    return Tracking(
        general["MatchId"], ATTRIBUTION, player_ids, *(np.concatenate(p) for p in zip(*parts, strict=True))
    )


def load_tracking(match_id: str) -> Tracking:
    """Download the positions of one of MATCHES (400 MB) and convert them."""
    event_xml, meta_xml = (fetch_bytes(get_IDSSE_url(match_id, kind)) for kind in ("event", "meta"))
    with fetch_file(get_IDSSE_url(match_id, "tracking")) as file:
        return convert_tracking(file, event_xml, meta_xml)
