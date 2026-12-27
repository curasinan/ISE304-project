import pytest

from tacticlens_ml.loaders import metrica
from tacticlens_ml.schema import BodyPart, EventType, SetPiece, ShotOutcome

HEADER = (
    "Team,Type,Subtype,Period,Start Frame,Start Time [s],End Frame,End Time [s],From,To,"
    "Start X,Start Y,End X,End Y"
)
IDS = {"Home": "Home", "Away": "Away"}
# Home attacks to the right in the first half and to the left in the second.
SHOTS = ["Home,SHOT,OFF TARGET-OUT,1,1,900,2,901,P9,,0.9,0.5,1.02,0.4"]


def convert(*rows):
    return metrica.convert_records(metrica.read_csv("\n".join((HEADER, *rows))), IDS)


def test_passes_and_the_set_piece_before_them():
    events = convert(
        "Home,SET PIECE,KICK OFF,1,1,10,1,10,P1,,NaN,NaN,NaN,NaN",
        "Home,PASS,,1,1,10,2,11,P1,P2,0.5,0.25,0.6,0.5",
        "Home,BALL LOST,HEAD-INTERCEPTION,1,3,12,4,13,P2,,0.6,0.5,0.7,0.5",
        "Away,PASS,GOAL KICK,1,5,20,6,21,P3,P4,0.95,0.5,0.6,1.1",
        "Away,BALL LOST,THEFT,1,7,22,7,22,P4,,0.6,0.5,NaN,NaN",
        *SHOTS,
    )
    assert len(events) == 6  # one event per row
    set_piece, first, lost, goal_kick, theft, _ = events
    assert set_piece.type is EventType.OTHER
    assert (first.completed, first.set_piece, first.related_player_id) == (True, SetPiece.KICK_OFF, "P2")
    assert (first.x, first.y, first.seconds) == (52.5, 17, 0)
    assert (lost.type, lost.completed, lost.set_piece) == (EventType.PASS, False, None)
    assert lost.body_part is BodyPart.HEAD
    assert goal_kick.set_piece is SetPiece.GOAL_KICK
    assert (goal_kick.x, goal_kick.y) == (pytest.approx(5.25), 34)  # seen by the away team
    assert goal_kick.end_y == 0  # outside the pitch, moved to the touchline
    assert theft.type is EventType.BALL_LOST


def test_teams_change_ends():
    away = "Away,RECOVERY,,2,1,3000,1,3000,P1,,0.5,0.5,NaN,NaN"
    first, _, second = convert(
        *SHOTS, away, "Home,SHOT,HEAD-ON TARGET-GOAL,2,1,3000,2,3001,P9,,0.1,0.5,0,0.5"
    )
    assert first.x == second.x == 94.5
    assert (second.shot_outcome, second.body_part) == (ShotOutcome.GOAL, BodyPart.HEAD)
    assert second.seconds == 0


@pytest.mark.parametrize(
    ("subtype", "defender", "attacker"),
    [
        ("TACKLE", EventType.TACKLE, EventType.OTHER),
        ("GROUND", EventType.CHALLENGE, EventType.OTHER),
        ("AERIAL", EventType.AERIAL, EventType.AERIAL),
        ("GROUND-FAULT", EventType.FOUL, EventType.OTHER),
    ],
)
def test_duels_count_once_for_the_defender(subtype, defender, attacker):
    events = convert(
        "Away,PASS,,1,1,10,2,11,P1,P2,0.5,0.5,0.4,0.5",
        f"Home,CHALLENGE,{subtype}-LOST,1,3,12,3,12,P9,,0.4,0.5,NaN,NaN",
        f"Away,CHALLENGE,{subtype}-WON,1,3,12.1,3,12.1,P2,,0.4,0.5,NaN,NaN",
        *SHOTS,
    )
    assert (events[1].type, events[2].type) == (defender, attacker)


@pytest.mark.parametrize(
    ("kind", "subtype", "expected"),
    [
        ("BALL OUT", "WOODWORK-GOAL", EventType.OWN_GOAL),
        ("BALL OUT", "CLEARANCE", EventType.CLEARANCE),
        ("BALL OUT", "", EventType.PASS),
        ("RECOVERY", "INTERCEPTION", EventType.INTERCEPTION),
        ("RECOVERY", "", EventType.RECOVERY),
        ("CARD", "YELLOW", EventType.CARD),
        ("FAULT RECEIVED", "", EventType.OTHER),
    ],
)
def test_event_types(kind, subtype, expected):
    row = f"Away,{kind},{subtype},1,1,10,2,11,P1,,0.5,0.5,0.4,0.5"
    assert convert(row, *SHOTS)[0].type is expected


def test_unknown_direction_is_an_error():
    with pytest.raises(ValueError, match="direction of play"):
        convert(
            "Home,PASS,,1,1,10,2,11,P1,P2,0.5,0.5,0.4,0.5", "Away,PASS,,1,1,10,2,11,P1,P2,0.5,0.5,0.4,0.5"
        )
    with pytest.raises(ValueError, match="two teams"):
        convert(*SHOTS)


def test_load_csv_game(monkeypatch):
    rows = "\n".join((HEADER, *SHOTS, "Away,PASS,,1,1,10,2,11,P1,P2,0.5,0.5,0.4,0.5"))
    monkeypatch.setattr(metrica, "fetch_bytes", lambda url: rows.encode())
    match = metrica.load(1)
    assert match.source_event_count == 2
    assert {p.player_id: p.seconds_played for p in match.players} == {"P1": None, "P9": None}
    with pytest.raises(LookupError):
        metrica.load(4)


def test_json_records():
    place = {"x": 0.5, "y": 0.5, "time": 3.0}
    raw = {"team": {"id": "T"}, "period": 1, "start": place, "end": {**place, "x": None}, "from": {"id": "P"}}
    one = {**raw, "type": {"name": "PASS"}, "subtypes": {"name": "HEAD"}, "to": {"id": "Q"}}
    many = {**raw, "type": {"name": "SHOT"}, "subtypes": [{"name": "HEAD"}, {"name": "GOAL"}], "to": None}
    first, second = metrica.read_json({"data": [one, many]})
    assert (first.subtypes, first.receiver, first.start, first.end) == ({"HEAD"}, "Q", (0.5, 0.5), None)
    assert (second.subtypes, second.receiver) == ({"HEAD", "GOAL"}, None)
