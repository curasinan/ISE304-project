import json

import pytest
from sqlalchemy import func, select, update

from app.models import Appearance, Event, Match, MetricResult, User
from app.seed import SAMPLE, main, seed
from tests.conftest import PASSWORD, error

MATCH = "/matches/match-kadikoy"
VIEWS = ["/shots", "/heatmap?side=home", "/pass-network?side=home", "/metrics"]


def test_list_of_a_season(demo):
    found = demo.player.get("/matches?season_id=season-2026").json()
    assert [m["match_id"] for m in found] == ["match-kadikoy", "match-moda"]
    assert found[0] == {
        "match_id": "match-kadikoy",
        "match_date": "2026-12-06",
        "home_team": "ITU Football",
        "away_team": "Kadıköy United",
        "home_score": 2,
        "away_score": 1,
        "source": "sample",
        "has_tracking": False,
    }
    assert demo.stranger.get("/matches?season_id=season-2026").json() == []
    error(demo.coach.get("/matches"), 422, "invalid_input", "season_id")


def test_match_with_its_line_up(demo):
    match = demo.player.get(MATCH).json()
    assert (match["season_label"], match["periods"]) == ("2026/27", [1, 2])
    assert match["team_id"] == "team-itu"
    assert [p["side"] for p in match["players"]] == ["home"] * 11 + ["away"] * 11
    assert match["players"][1] == {
        "player_id": "player-3",
        "name": "Can Aydın",
        "side": "home",
        "position": "LB",
        "shirt_number": 3,
    }


@pytest.mark.parametrize("view", VIEWS)
def test_views_are_for_staff_of_the_team(demo, client, view):
    assert demo.coach.get(MATCH + view).status_code == 200
    assert demo.analyst.get(MATCH + view).status_code == 200
    error(demo.player.get(MATCH + view), 403, "forbidden")
    error(demo.stranger.get(MATCH + view), 404, "match_not_found")
    error(demo.coach.get("/matches/unknown" + view), 404, "match_not_found")
    error(client.get("/api" + MATCH + view), 401, "invalid_token")


def test_shots(demo):
    shots = demo.coach.get(MATCH + "/shots").json()
    assert len(shots) == 25
    assert shots[0].pop("event_id")
    assert shots[0] == {
        "side": "home",
        "player_id": "player-11",
        "player_name": "Yiğit Koç",
        "period": 1,
        "minute": 6,
        "x": 92.9,
        "y": 18.0,
        "body_part": "left_foot",
        "situation": "open_play",
        "outcome": "off_target",
        "xg": 0.07,
    }
    assert {s["xg"] for s in demo.coach.get("/matches/match-moda/shots").json()} == {None}


def heatmap(user, query):
    return user.get(f"{MATCH}/heatmap?{query}").json()


def test_heatmap(demo):
    full = heatmap(demo.coach, "side=home")
    assert (len(full["counts"]), {len(row) for row in full["counts"]}) == (14, {21})
    assert sum(map(sum, full["counts"])) == full["events"] > 0
    halves = [heatmap(demo.coach, f"side=home&period={p}")["events"] for p in (1, 2)]
    assert sum(halves) == full["events"]
    keeper = heatmap(demo.coach, "side=home&player_id=player-1")
    assert 0 < keeper["events"] < full["events"]
    assert heatmap(demo.coach, "side=away&player_id=player-1")["events"] == 0
    error(demo.coach.get(f"{MATCH}/heatmap?side=left"), 422, "invalid_input", "side")


def test_an_action_on_the_far_corner_stays_in_the_grid(demo, db):
    db.execute(update(Event).values(x=105, y=68))
    db.commit()
    result = heatmap(demo.coach, "side=home")
    assert result["counts"][13][20] == result["events"]


def test_pass_network(demo):
    def network(query=""):
        return demo.coach.get(f"{MATCH}/pass-network?side=home{query}").json()

    full = network()
    assert full["first_substitution"] == 62
    assert len(full["nodes"]) == 11
    pairs = [frozenset((link["player_a"], link["player_b"])) for link in full["links"]]
    assert len(pairs) == len(set(pairs))
    assert all(len(pair) == 2 for pair in pairs)
    # Every completed pass is on one link and on the node of the player who made it.
    made = sum(node["passes"] for node in full["nodes"])
    assert made == sum(link["passes"] for link in full["links"])
    assert made == sum(n["passes"] for p in (1, 2) for n in network(f"&period={p}")["nodes"])
    assert 0 < sum(n["passes"] for n in network("&until_substitution=true")["nodes"]) < made


def test_metrics_of_the_demo_match(demo):
    result = demo.coach.get(MATCH + "/metrics").json()
    home, away = result["teams"]["home"], result["teams"]["away"]
    assert home["possession"] + away["possession"] == 100
    assert (home["shots"], home["shots_on_target"], home["goals"], home["xg"]) == (14, 6, 2, 1.62)
    assert (away["shots"], away["goals"], away["xg"]) == (11, 1, 2.48)
    assert len(result["players"]) == 22
    moda = demo.coach.get("/matches/match-moda/metrics").json()
    assert moda["teams"]["home"]["xg"] is None


def test_metrics_are_stored_until_the_match_data_change(demo, db):
    def shots():
        metrics = demo.coach.get(MATCH + "/metrics").json()
        return metrics["teams"]["home"]["shots"]

    assert shots() == 14
    of_match = Event.match_id == "match-kadikoy"
    db.query(Event).filter(of_match, Event.type == "shot", Event.minute == 6).delete()
    db.commit()
    assert shots() == 14  # from the stored result
    db.execute(update(Match).values(data_version=2))
    db.commit()
    assert shots() == 13
    assert db.query(MetricResult).count() == 1


def test_only_the_coach_deletes_a_match_and_all_that_belongs_to_it(demo, db):
    demo.coach.get(MATCH + "/metrics")
    error(demo.analyst.delete(MATCH), 403, "forbidden")
    error(demo.stranger.delete(MATCH), 404, "match_not_found")
    assert demo.coach.delete(MATCH).status_code == 204
    error(demo.coach.get(MATCH), 404, "match_not_found")
    for table in (Event, Appearance, MetricResult):
        rows = select(func.count()).select_from(table).filter_by(match_id="match-kadikoy")
        assert db.scalar(rows) == 0


def test_the_demo_data_are_loaded_once(db):
    assert seed(db, PASSWORD)
    users = db.query(User).count()
    assert not seed(db, PASSWORD)
    assert db.query(User).count() == users
    assert len(json.loads(SAMPLE.read_text(encoding="utf-8"))["matches"]) == 3


def test_the_demo_accounts_need_a_password(settings):
    with pytest.raises(SystemExit, match="DEMO_PASSWORD"):
        main(settings)
