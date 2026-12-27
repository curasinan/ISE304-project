"""Metrics against values worked out by hand."""

import pytest
from builders import a_match, a_pass, a_shot, event

from tacticlens_ml.metrics import is_progressive, match_metrics
from tacticlens_ml.schema import EventType, SetPiece, ShotOutcome


def teams(*events):
    return match_metrics(a_match(*events)).teams


def test_possession_and_pass_accuracy():
    a, b = teams(a_pass(), a_pass(), a_pass(completed=False), a_pass("B"))
    assert (a.passes, a.passes_completed) == (3, 2)
    assert a.possession == 0.75
    assert b.possession == 0.25
    assert a.pass_accuracy == pytest.approx(2 / 3)


def test_ratios_are_none_without_events():
    a, _ = teams()
    assert (a.possession, a.pass_accuracy, a.ppda, a.field_tilt) == (None, None, None, None)
    assert (a.shots, a.xg) == (0, 0)


@pytest.mark.parametrize(
    ("event_", "expected"),
    [
        (a_pass(x=65, y=34, end_x=75, end_y=34), True),  # 40 m -> 30 m, exactly 25 %
        (a_pass(x=65, y=34, end_x=74.9, end_y=34), False),
        (a_pass(x=65, y=34, end_x=105, end_y=4), True),  # 40 m -> 30 m, along the goal line
        (a_pass(x=65, y=34, end_x=90, end_y=34, completed=False), False),
        (a_pass(x=65, y=34, end_x=90, end_y=34, set_piece=SetPiece.THROW_IN), False),
        (a_pass(x=65, y=34), False),  # unknown end
        (event(EventType.CARRY, x=65, y=34, end_x=90, end_y=34), False),
    ],
)
def test_progressive_pass(event_, expected):
    assert is_progressive(event_) is expected


def test_shots_on_target_and_goals():
    a, b = teams(
        a_shot(outcome=ShotOutcome.GOAL),
        a_shot(outcome=ShotOutcome.SAVED),
        a_shot(outcome=ShotOutcome.BLOCKED),
        a_shot(outcome=ShotOutcome.POST),
        a_shot(outcome=ShotOutcome.OFF_TARGET),
        event(EventType.OWN_GOAL, "A"),
    )
    assert (a.shots, a.shots_on_target, a.goals) == (5, 2, 1)
    assert (b.shots, b.shots_on_target, b.goals, b.own_goals_for) == (0, 0, 1, 1)


def test_shootout_does_not_count():
    a, _ = teams(
        a_shot(outcome=ShotOutcome.GOAL, xg=0.5),
        a_shot(outcome=ShotOutcome.GOAL, xg=0.76, period=5, set_piece=SetPiece.PENALTY),
    )
    assert (a.shots, a.goals, a.xg) == (1, 1, 0.5)


def test_penalty_during_the_match_counts():
    a, _ = teams(a_shot(outcome=ShotOutcome.GOAL, xg=0.76, set_piece=SetPiece.PENALTY))
    assert (a.goals, a.xg) == (1, 0.76)


def test_ppda():
    # B passes in its own 60 % (x <= 63 for B); A defends in the same area (x >= 42 for A).
    a, b = teams(
        a_pass("B", x=10),
        a_pass("B", x=40),
        a_pass("B", x=63, completed=False),
        a_pass("B", x=64),  # outside
        event(EventType.TACKLE, x=42, y=30),
        event(EventType.FOUL, x=80, y=30),
        event(EventType.INTERCEPTION, x=41, y=30),  # outside
        event(EventType.RECOVERY, x=80, y=30),  # not a defensive action of PPDA
    )
    assert a.ppda == 1.5
    assert b.ppda is None


def test_challenge_counts_for_ppda():
    a, _ = teams(a_pass("B", x=10), event(EventType.CHALLENGE, x=90, y=1))
    assert a.ppda == 1


def test_field_tilt():
    a, b = teams(a_pass(x=70), a_pass(x=90), a_pass(x=100), a_pass(x=69.9), a_pass("B", x=80))
    assert a.field_tilt == 0.75
    assert b.field_tilt == 0.25


def test_team_xg_is_the_sum_of_its_shots():
    a, _ = teams(a_shot(xg=0.1), a_shot(xg=0.25), a_shot())
    assert a.xg == pytest.approx(0.35)
    assert a.shots_without_xg == 1
    assert teams(a_shot())[0].xg is None


def test_player_summary():
    metrics = match_metrics(
        a_match(
            a_pass(x=65, y=34, end_x=90, end_y=34),
            a_pass(),
            a_shot(outcome=ShotOutcome.GOAL, xg=0.3),
            a_shot(player_id="A2", xg=0.9),
        )
    )
    ann, bea = metrics.players
    assert (ann.minutes, ann.passes, ann.progressive_passes, ann.shots, ann.goals) == (90, 2, 1, 1, 1)
    assert ann.xg == 0.3
    assert (bea.minutes, bea.passes, bea.xg) == (None, 0, 0)
    assert metrics.attribution
