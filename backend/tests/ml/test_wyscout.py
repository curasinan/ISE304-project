import pytest

from tacticlens_ml.loaders import wyscout
from tacticlens_ml.schema import BodyPart, SetPiece, ShotOutcome


def raw(event="Shot", sub_event="Shot", tags=(402,), positions=({"x": 90, "y": 50}, {"x": 0, "y": 0})):
    return {
        "id": 1,
        "eventName": event,
        "subEventName": sub_event,
        "tags": [{"id": t} for t in tags],
        "positions": list(positions),
        "matchPeriod": "2H",
        "eventSec": 3.5,
        "teamId": 1,
        "playerId": 2,
    }


@pytest.mark.parametrize(
    ("tags", "outcome"),
    [
        ((101, 1801), ShotOutcome.GOAL),
        ((1801,), ShotOutcome.SAVED),
        ((2101, 1802), ShotOutcome.BLOCKED),
        ((1217, 1802), ShotOutcome.POST),
        ((1212, 1802), ShotOutcome.OFF_TARGET),
    ],
)
def test_outcomes(tags, outcome):
    assert wyscout.convert_shot(raw(tags=tags)).shot_outcome is outcome


def test_place_body_part_and_set_piece():
    header = wyscout.convert_shot(raw(tags=[403], positions=[{"x": 84, "y": 19}]))
    assert (header.x, header.y) == (88.5, pytest.approx(13.84))  # y = 0 is the left touchline
    assert (header.body_part, header.period) == (BodyPart.HEAD, 2)
    assert wyscout.convert_shot(raw(tags=[401])).body_part is BodyPart.LEFT_FOOT
    assert wyscout.convert_shot(raw("Free Kick", "Penalty")).set_piece is SetPiece.PENALTY
    assert wyscout.convert_shot(raw("Free Kick", "Free kick shot")).set_piece is SetPiece.FREE_KICK
    assert wyscout.convert_shot(raw(positions=[])).x is None


def test_other_events_are_not_shots():
    assert wyscout.convert_shot(raw("Pass", "Cross")) is None


def test_matches_that_overlap_with_statsbomb_are_left_out(monkeypatch):
    index = "\n".join(
        f"|[{i}](files/{i}.json)|A - B, 1 - 0|date|matches_{name}.json|"
        for i, name in ((1, "England"), (2, "Spain"), (3, "World_Cup"))
    )
    monkeypatch.setattr(wyscout, "fetch_bytes", lambda url: index.encode())
    assert wyscout.match_index() == {"1": "England"}
