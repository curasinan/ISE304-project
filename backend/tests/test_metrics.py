"""Metrics against values worked out by hand."""

import pytest
from builders import a_match, a_pass, a_shot, assert_players_add_up, event

from tacticlens_ml.metrics import MatchMetrics, is_progressive, match_metrics, season_summaries
from tacticlens_ml.schema import EventType, Player, SetPiece, ShotOutcome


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


def test_player_accuracy_and_shots_on_target():
    ann, bea = match_metrics(
        a_match(
            *(a_pass(), a_pass(), a_pass(), a_pass(completed=False)),
            *(a_shot(outcome=o) for o in (ShotOutcome.GOAL, ShotOutcome.SAVED, ShotOutcome.BLOCKED)),
        )
    ).players
    assert (ann.passes_completed, ann.pass_accuracy) == (3, 0.75)
    assert (ann.shots, ann.shots_on_target, ann.shots_without_xg, ann.xg) == (3, 2, 3, None)
    assert (bea.pass_accuracy, bea.shots_on_target) == (None, 0)


def test_player_values_add_up_to_the_team_values():
    match = a_match(
        a_pass(x=65, y=34, end_x=90, end_y=34),
        a_pass(player_id="A2", completed=False),
        a_shot(outcome=ShotOutcome.GOAL, xg=0.3),
        a_shot(player_id="A2", xg=0.2),
        event(EventType.OWN_GOAL, "B"),
    )
    match.players.append(Player(player_id="A2", name="Ada", team_id="A"))
    metrics = match_metrics(match)
    assert_players_add_up(metrics)
    assert metrics.teams[0].goals == 2  # one of them is the own goal


def one_match(match_id: str, *events, seconds=5400) -> MatchMetrics:
    match = a_match(*events).model_copy(update={"match_id": match_id})
    match.players[0].seconds_played = seconds
    return match_metrics(match)


def test_season_summary():
    first = one_match("1", a_pass(), a_shot(outcome=ShotOutcome.GOAL, xg=0.3), seconds=5400)
    second = one_match("2", a_pass(completed=False), a_pass(completed=False), a_shot(xg=0.1), seconds=1800)
    bench = one_match("3", seconds=0)
    ann, bea = season_summaries([first, second, bench])
    assert (ann.player_id, ann.team_id, ann.matches, ann.minutes) == ("A1", "A", 2, 120)
    assert (ann.passes, ann.passes_completed) == (3, 1)
    assert ann.pass_accuracy == pytest.approx(1 / 3)  # not the mean of 100 % and 0 %
    assert (ann.shots, ann.shots_on_target, ann.goals) == (2, 2, 1)
    assert ann.xg == pytest.approx(0.4)
    assert bea.minutes is None


def test_season_minutes_and_xg_are_unknown_when_a_part_is():
    ann, _ = season_summaries([one_match("1", a_shot()), one_match("2", seconds=None)])
    assert (ann.matches, ann.minutes, ann.xg, ann.shots_without_xg) == (2, None, None, 1)


def test_a_match_counts_once_in_a_season():
    with pytest.raises(ValueError, match="given twice"):
        season_summaries([one_match("1"), one_match("1")])
    assert season_summaries([]) == []
