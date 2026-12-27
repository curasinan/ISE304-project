"""Fixture events with values worked out by hand (FR-10, FR-11, FR-12)."""

import pytest

from app.metrics import compute_metrics, is_progressive
from app.models import Appearance, Event


def event(side, kind, x=50.0, outcome=None, *, player=None, xg=None, period=1, **more):
    values = {"y": 34.0, "end_x": x, "end_y": 34.0, "situation": "open_play", **more}
    return Event(
        side=side, type=kind, x=x, outcome=outcome, player_id=player, xg=xg, period=period, **values
    )


def passes(side, count, x, outcome="complete", **more):
    return [event(side, "pass", x, outcome, **more) for _ in range(count)]


def teams(events):
    return compute_metrics(events, [])["teams"]


def test_possession_and_accuracy():
    result = teams(
        [*passes("home", 6, 50), *passes("home", 3, 50, "incomplete"), *passes("away", 3, 50)]
    )
    assert (result["home"]["possession"], result["away"]["possession"]) == (75.0, 25.0)
    assert result["home"]["passing_accuracy"] == 66.7


def test_ppda_counts_both_sides_in_the_same_zone():
    # The pressing zone of the home team ends at 63 m for the passes of the away team and starts at
    # 42 m for its own defensive actions.
    events = [
        *passes("away", 8, 63),
        *passes("away", 5, 63.1),
        event("home", "tackle", 42),
        event("home", "interception", 80),
        event("home", "foul", 41.9),
        event("home", "clearance", 80),
    ]
    assert teams(events)["home"]["ppda"] == 4.0
    assert teams(events)["away"]["ppda"] is None


def test_field_tilt():
    result = teams([*passes("home", 3, 70), *passes("home", 9, 69.9), *passes("away", 1, 90)])
    assert (result["home"]["field_tilt"], result["away"]["field_tilt"]) == (75.0, 25.0)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({}, True),  # from 40 m to 30 m: exactly 25 % closer
        ({"end_x": 74.9}, False),
        ({"outcome": "incomplete"}, False),
        ({"situation": "corner"}, False),
        ({"end_x": None}, False),
    ],
)
def test_progressive_pass(change, expected):
    values = {
        "outcome": "complete",
        "situation": "open_play",
        "x": 65,
        "y": 34,
        "end_x": 75,
        "end_y": 34,
    }
    assert is_progressive(Event(**{**values, **change})) is expected


def test_shots_goals_and_xg():
    outcomes = ("goal", "saved", "post", "blocked", "off_target")
    events = [event("home", "shot", 95, outcome, xg=0.1) for outcome in outcomes]
    events.append(event("home", "shot", 94, "goal", xg=0.76, period=5))  # penalty shoot-out
    home = teams(events)["home"]
    assert [home[k] for k in ("shots", "shots_on_target", "goals", "xg")] == [5, 2, 1, 0.5]


def test_xg_is_null_until_every_shot_has_one():
    events = [event("home", "shot", 95, "saved", xg=xg) for xg in (0.1, None)]
    assert teams(events)["home"]["xg"] is None
    assert teams(events)["away"]["xg"] == 0


def test_players_add_up_to_the_team():
    line_up = [
        Appearance(player_id=p, side="home", minutes_played=m) for p, m in (("a", 90), ("b", 30))
    ]
    events = [*passes("home", 4, 50, player="a"), *passes("home", 2, 50, player="b")]
    events.append(event("home", "shot", 95, "goal", player="b", xg=0.4))
    result = compute_metrics(events, line_up)
    a, b = result["players"]["a"], result["players"]["b"]
    assert (a["minutes"], b["minutes"]) == (90, 30)
    for metric in ("passes", "progressive_passes", "shots", "shots_on_target", "goals", "xg"):
        assert a[metric] + b[metric] == result["teams"]["home"][metric]


def test_a_match_without_events():
    home = teams([])["home"]
    assert home["possession"] is None
    assert (home["passes"], home["shots"], home["xg"]) == (0, 0, 0)
