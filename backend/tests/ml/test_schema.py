import pytest
from builders import a_match, a_pass, event
from pydantic import ValidationError

from tacticlens_ml.playing_time import Change, seconds_played
from tacticlens_ml.schema import EventType, Match


def test_event_count_must_equal_the_source():
    data = a_match(a_pass()).model_dump()
    data["source_event_count"] = 2
    with pytest.raises(ValidationError, match="1 events imported, the source has 2"):
        Match(**data)


def test_unknown_team_is_rejected():
    with pytest.raises(ValidationError, match="unknown teams"):
        a_match(a_pass("C"))


def test_pass_and_shot_need_their_own_fields():
    with pytest.raises(ValidationError, match="completed"):
        event(EventType.PASS)
    with pytest.raises(ValidationError, match="shot_outcome"):
        event(EventType.SHOT)


def test_coordinates_outside_the_pitch_are_rejected():
    with pytest.raises(ValidationError):
        a_pass(x=106)


def test_opponent():
    match = a_match()
    assert (match.opponent("A"), match.opponent("B")) == ("B", "A")
    with pytest.raises(KeyError):
        match.opponent("C")


def test_seconds_played():
    played = seconds_played(
        ["starter", "off", "red"],
        [
            Change(2, 600, "off", on=False),
            Change(2, 600, "sub", on=True),
            Change(1, 100, "red", on=False),
            Change(5, 10, "starter", on=False),  # changes in the shootout are ignored
        ],
        {1: 2800, 2: 3000, 5: 500},
    )
    assert played == {"starter": 5800, "off": 3400, "sub": 2400, "red": 100}


def test_player_who_leaves_for_treatment_and_returns():
    changes = [Change(1, 100, "p", on=False), Change(1, 160, "p", on=True)]
    assert seconds_played(["p"], changes, {1: 2700}) == {"p": 2640}
