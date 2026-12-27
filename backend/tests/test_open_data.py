"""Checks against the real open data (network). TACTICLENS_CHECK_MATCHES sets how many matches are read."""

import os
import random
from collections import Counter

import pytest
from builders import assert_players_add_up

from tacticlens_ml.fetch import fetch_json
from tacticlens_ml.loaders import idsse, metrica, statsbomb
from tacticlens_ml.metrics import match_metrics
from tacticlens_ml.xg.model import add_xg

pytestmark = pytest.mark.network


def recount(records):
    """Count straight from the raw JSON, without the loader."""
    counts = Counter()
    for r in records:
        if r["period"] == 5:
            continue
        team, kind = str(r["team"]["id"]), r["type"]["name"]
        if kind == "Pass":
            counts[team, "passes"] += 1
            counts[team, "passes_completed"] += "outcome" not in r["pass"]
        elif kind == "Shot":
            outcome = r["shot"]["outcome"]["name"]
            counts[team, "shots"] += 1
            counts[team, "shots_on_target"] += outcome in ("Goal", "Saved", "Saved to Post")
            counts[team, "goals"] += outcome == "Goal"
        elif kind == "Own Goal For":
            counts[team, "goals"] += 1
    return counts


def test_statsbomb_counts_and_scores():
    matches = [m for c in statsbomb.competitions() for m in seasons(c)]
    size = int(os.environ.get("TACTICLENS_CHECK_MATCHES", "10"))
    wrong_scores = []
    for info in random.Random(0).sample(matches, size):
        records = fetch_json(statsbomb.events_url(info["match_id"]))
        match = statsbomb.convert_match(records, info)
        assert len(match.events) == len(records)
        counts = recount(records)
        metrics = match_metrics(add_xg(match))
        assert_players_add_up(metrics)
        teams = metrics.teams
        for team in teams:
            for name in ("passes", "passes_completed", "shots", "shots_on_target", "goals"):
                assert getattr(team, name) == counts[team.team_id, name], (info["match_id"], name)
        if [t.goals for t in teams] != [info["home_score"], info["away_score"]]:
            wrong_scores.append(
                (info["match_id"], [t.goals for t in teams], info["home_score"], info["away_score"])
            )
        assert all(p.seconds_played <= 9000 for p in match.players)
    assert not wrong_scores


def seasons(competition):
    return statsbomb.matches(competition["competition_id"], competition["season_id"])


@pytest.mark.parametrize(
    ("match_id", "score"),
    list(zip(idsse.MATCHES, [[1, 2], [3, 0], [0, 1], [4, 0], [1, 0], [3, 1], [1, 2]], strict=True)),
)
def test_idsse_scores(match_id, score):
    metrics = match_metrics(idsse.load(match_id))
    assert [t.goals for t in metrics.teams] == score
    assert_players_add_up(metrics)


@pytest.mark.parametrize(("game", "rows"), [(1, 1745), (2, 1935), (3, 3620)])
def test_metrica_keeps_every_event(game, rows):
    match = metrica.load(game)
    assert len(match.events) == rows
    # The files have no score, but every goal and both halves are followed by a kick-off.
    kick_offs = sum(e.set_piece == "kick_off" for e in match.events)
    retaken = {2: 1}.get(game, 0)
    metrics = match_metrics(match)
    assert sum(t.goals for t in metrics.teams) == kick_offs - 2 - retaken
    assert_players_add_up(metrics)
