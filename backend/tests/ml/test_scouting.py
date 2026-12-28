"""Profiles and similar players, against values worked out by hand."""

import numpy as np
import pytest
from builders import a_pass, a_shot, event
from test_statsbomb import HOME, INFO, raw, starting_eleven

from tacticlens_ml.schema import EventType, SetPiece, ShotOutcome
from tacticlens_ml.scouting import pool
from tacticlens_ml.scouting.pool import MIN_MINUTES, MatchRow, combine, load_pool, match_rows
from tacticlens_ml.scouting.profile import MEASURES, Totals, match_totals, profile
from tacticlens_ml.scouting.similarity import Candidate, most_similar, scores

COMPETITION = {
    "competition_id": 1,
    "season_id": 2,
    "competition_name": "Cup",
    "season_name": "2024",
    "competition_gender": "female",
}


def test_profile_of_a_sample_player():
    totals = match_totals(
        [
            a_pass(x=30, y=10),
            a_pass(x=50, y=64, completed=False),
            a_pass(x=65, y=34, end_x=90, end_y=34),
            a_shot(outcome=ShotOutcome.GOAL, xg=0.3),
            a_shot(outcome=ShotOutcome.GOAL, xg=0.76, period=5, set_piece=SetPiece.PENALTY),
            event(EventType.TACKLE, x=30, y=1),
            event(EventType.INTERCEPTION),
            event(EventType.CHALLENGE),  # beaten by a dribble
            event(EventType.CLEARANCE),
            event(EventType.DRIBBLE),
        ],
        minutes=45,
    )
    assert (totals.matches, totals.goals, totals.shots_on_target) == (1, 1, 1)
    values = profile(totals, "statsbomb")
    assert list(values) == list(MEASURES)
    assert values == {
        "passes": 6,
        "pass_accuracy": pytest.approx(2 / 3),
        "progressive_passes": 2,
        "shots": 2,
        "xg": pytest.approx(0.6),
        "defensive_actions": 4,
        "clearances": 2,
        "dribbles": 2,
        "advance": pytest.approx(145 / 3),
        "width": pytest.approx((24 + 30 + 0) / 3),
    }


def test_unknown_values_are_none():
    assert set(profile(Totals(), "statsbomb").values()) == {None}
    values = profile(match_totals([a_shot(), a_pass(x=None, y=None)], 90), "idsse")
    assert (values["xg"], values["clearances"], values["dribbles"]) == (None, None, None)
    assert (values["advance"], values["shots"]) == (None, 1)


def test_totals_add_up():
    one = match_totals([a_pass(), a_pass(completed=False)], 90)
    both = one + match_totals([a_pass()], 30)
    assert (both.matches, both.minutes, both.passes, both.passes_completed) == (2, 120, 3, 2)
    assert profile(both, "statsbomb")["passes"] == 2.25


def row(player="7", team="A", minutes=300.0, position="CF", **totals):
    return MatchRow(
        player_id=player,
        name=f"Player {player}",
        team=team,
        position=position,
        totals=Totals(matches=1, minutes=minutes, **totals),
    )


def test_combine_makes_one_profile_per_season():
    rows = [row(passes=10), row(team="B", position="LW", passes=5, minutes=301), row("8", minutes=449)]
    (player,) = combine(COMPETITION, rows)
    assert player.profile_id == "sb-1-2-7"
    assert (player.team, player.position, player.gender) == ("B", "LW", "female")
    assert (player.totals.matches, player.totals.passes, player.totals.minutes) == (2, 15, 601)


def test_match_rows():
    end = raw("Pass", player=1, time="00:45:00.000", location=[60, 40], **{"pass": {}})
    records = [starting_eleven(HOME, [1, 2]), end]
    entry = {"player_id": 1, "player_nickname": "Ann", "positions": [{"position": "Right Center Back"}]}
    first, second = match_rows(records, INFO, [{"lineup": [entry]}])
    assert (first.name, first.team, first.position) == ("Ann", "Home", "RCB")
    assert (first.totals.minutes, first.totals.passes) == (45, 1)
    assert (second.name, second.position, second.totals.passes) == ("Player 2", None, 0)
    assert pool.short_position("Goalkeeper") == "GK"


def test_pool_file(tmp_path):
    players = combine(COMPETITION, [row(minutes=500)])
    pool.save(players, tmp_path / "pool.gz")
    assert load_pool.__wrapped__(tmp_path / "pool.gz") == tuple(players)


ONES = np.ones(len(MEASURES))


def candidate(key, value, person=None, **changes):
    return Candidate(key, person or key, {**dict.fromkeys(MEASURES, float(value)), **changes})


def test_known_neighbours_in_the_right_order():
    target = candidate("t", 0)
    others = [candidate("far", 5), candidate("near", 1), candidate("same", 0), target]
    found = most_similar(target, others, k=2, scale=ONES)
    assert [(f.key, f.score) for f in found] == [("same", 1), ("near", 0.5)]
    assert most_similar(target, [target], k=2, scale=ONES) == []


def test_a_person_appears_once_and_never_the_player_himself():
    target = candidate("t-2024", 0, person="t")
    others = [
        candidate("t-2023", 0, person="t"),
        candidate("b-2023", 2, person="b"),
        candidate("b-2024", 1, person="b"),
        candidate("c", 3),
    ]
    assert [f.key for f in most_similar(target, others, k=5, scale=ONES)] == ["b-2024", "c"]


def test_missing_measures_are_left_out_of_the_distance():
    three = dict.fromkeys(("shots", "xg", "width"))
    five = dict.fromkeys(("shots", "xg", "width", "advance", "passes"))
    found = most_similar(candidate("t", 0), [candidate("a", 1, **three), candidate("b", 0, **five)], 5, ONES)
    assert [(f.key, f.score) for f in found] == [("a", 0.5)]  # b has only five measures left


def test_measures_are_compared_by_their_spread():
    a, b = np.zeros(len(MEASURES)), np.zeros(len(MEASURES))
    a[0], b[1] = 10, 0.1
    scale = np.where(np.arange(len(MEASURES)) == 0, 10, 0.1)
    first, second = scores(np.zeros(len(MEASURES)), np.array([a, b]), scale)
    assert first == pytest.approx(second)


# --- the published pool


def test_the_pool_is_complete():
    players = load_pool()
    assert len({p.profile_id for p in players}) == len(players) > 3000
    assert {p.gender for p in players} == {"female", "male"}
    for p in players:
        assert p.totals.minutes >= MIN_MINUTES
        assert None not in profile(p.totals, "statsbomb").values(), p.name
        assert p.totals.passes_completed <= p.totals.passes
        assert p.totals.goals <= p.totals.shots_on_target <= p.totals.shots


def test_similar_players_play_in_similar_places():
    """Not told to the search: goalkeepers are found for goalkeepers, forwards for forwards."""
    pairs = [(p, Candidate(p.profile_id, p.player_id, profile(p.totals, "statsbomb"))) for p in load_pool()]
    position = {p.profile_id: p.position for p, _ in pairs}
    rng = np.random.default_rng(0)
    for name in ("GK", "CF"):
        targets = [c for p, c in pairs if p.position == name]
        found = [
            position[s.key]
            for i in rng.choice(len(targets), 20, replace=False)
            for s in most_similar(targets[i], [c for _, c in pairs], 5)
        ]
        groups = {"GK": {"GK"}, "CF": {"CF", "RCF", "LCF", "SS", "LW", "RW", "CAM", "RAM", "LAM"}}
        assert np.mean([f in groups[name] for f in found]) > 0.9, name
