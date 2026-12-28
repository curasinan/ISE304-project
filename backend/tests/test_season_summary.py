"""The player summary of a season (FR-12)."""

from collections import Counter

from sqlalchemy import update

from app.models import Appearance, Event, Match
from tests.conftest import error

SEASON = "/teams/team-itu/seasons/season-2026/players"
MATCHES = ("match-kadikoy", "match-moda")
COUNTS = ("passes", "progressive_passes", "shots", "shots_on_target", "goals")


def metrics(user, match_id):
    return user.get(f"/matches/{match_id}/metrics").json()


def test_a_season_is_the_sum_of_its_matches(demo, db):
    season = demo.analyst.get(SEASON).json()
    assert (season["season_id"], season["label"]) == ("season-2026", "2026/27")
    assert season["matches"] == 2  # not the match of the season before
    of_matches = [metrics(demo.coach, m)["players"] for m in MATCHES]
    ours = [p for p in season["players"] if p["team_name"] == "ITU Football"]
    assert len(ours) == 11
    for player in ours:
        parts = [m[player["player_id"]] for m in of_matches]
        assert player["matches"] == 2
        for name in ("minutes", *COUNTS):
            assert player[name] == sum(p[name] for p in parts), name
        passes = db.query(Event).filter(
            Event.match_id.in_(MATCHES),
            Event.type == "pass",
            Event.player_id == player["player_id"],
        )
        completed = passes.filter(Event.outcome == "complete").count()
        assert player["passing_accuracy"] == round(100 * completed / passes.count(), 1)
        xg = [p["xg"] for p in parts]
        assert player["xg"] == (None if None in xg else round(sum(xg), 2))


def test_the_players_add_up_to_the_teams(demo):
    season = demo.coach.get(SEASON).json()
    players, teams = Counter(), Counter()
    for p in season["players"]:
        players.update({name: p[name] for name in COUNTS})
    for match_id in MATCHES:
        for team in metrics(demo.coach, match_id)["teams"].values():
            teams.update({name: team[name] for name in COUNTS})
    assert players == teams


def test_a_player_of_two_teams_has_a_row_for_each(demo):
    rows = [p for p in demo.coach.get(SEASON).json()["players"] if p["player_id"] == "opponent-9"]
    assert {(p["team_name"], p["matches"]) for p in rows} == {
        ("Kadıköy United", 1),
        ("Moda Athletic", 1),
    }


def test_missing_minutes_and_players_on_the_bench(demo, db):
    appearance = update(Appearance).where(Appearance.match_id == "match-moda")
    db.execute(appearance.where(Appearance.player_id == "player-1").values(minutes_played=None))
    of_bench = (Event.match_id == "match-moda", Event.player_id == "player-3")
    db.query(Event).filter(*of_bench).delete()
    db.execute(appearance.where(Appearance.player_id == "player-3").values(minutes_played=0))
    db.commit()
    rows = {p["player_id"]: p for p in demo.coach.get(SEASON).json()["players"]}
    assert (rows["player-1"]["matches"], rows["player-1"]["minutes"]) == (2, None)
    assert (rows["player-3"]["matches"], rows["player-3"]["minutes"]) == (1, 90)


def test_a_season_follows_the_match_data(demo, db):
    def goals():
        return sum(p["goals"] for p in demo.coach.get(SEASON).json()["players"])

    before = goals()
    db.query(Event).filter_by(match_id="match-kadikoy", outcome="goal").delete()
    db.execute(update(Match).values(data_version=2))
    db.commit()
    assert goals() == before - 3


def test_a_season_without_matches(demo):
    new = demo.coach.post("/teams/team-itu/seasons", json={"label": "2027/28"}).json()
    empty = demo.coach.get(f"/teams/team-itu/seasons/{new['season_id']}/players").json()
    assert (empty["matches"], empty["players"]) == (0, [])


def test_who_may_see_a_season(demo, client):
    error(demo.player.get(SEASON), 403, "forbidden")
    error(demo.stranger.get(SEASON), 404, "team_not_found")
    assert client.get(f"/api{SEASON}").status_code == 401
    own = demo.stranger.post("/teams", json={"name": "Others", "season_label": "2026/27"}).json()
    path = f"/teams/{own['team_id']}/seasons/season-2026/players"
    error(demo.stranger.get(path), 404, "season_not_found")
