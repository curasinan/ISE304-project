import pytest
from sqlalchemy import select, update

from app import scouting
from app.models import Appearance, Match, Player, Season, Team
from app.scouting import Entry
from tacticlens_ml.scouting.profile import Totals
from tests.conftest import error

TEAM = {"team_id": "team-itu"}
CAN = "season-2026:player-3"


def players(user, **params):
    return user.get("/scouting/players", params={**TEAM, **params})


def similar(user, profile_id=CAN, **params):
    return user.get(f"/scouting/players/{profile_id}/similar", params={**TEAM, **params})


def entry(number, gender="male", person=None, **totals):
    fields = {
        "matches": 10,
        "minutes": 900,
        "passes": 300,
        "passes_completed": 200,
        "placed_passes": 300,
        "advance_sum": 9000,
        "width_sum": 3000,
        **totals,
    }
    return Entry(
        profile_id=f"sb-{number}",
        person=("statsbomb", person or str(number)),
        origin="open_data",
        source="statsbomb",
        name=f"Åsa {number}",
        team="Club",
        competition="Cup",
        season="2024",
        gender=gender,
        position="CB",
        totals=Totals(**fields),
        minutes_known=True,
    )


@pytest.fixture
def pool(monkeypatch):
    """A pool of four players: 1 and 2 are alike, 3 is 1 a year later, 4 is a woman."""
    entries = [entry(1), entry(2, passes=310), entry(3, person="1"), entry(4, gender="female")]
    found = {e.profile_id: (e, e.candidate()) for e in entries}
    monkeypatch.setattr(scouting, "pool", lambda: found)


def test_the_own_library_comes_first(demo, pool):
    found = players(demo.analyst).json()
    origins = [p["origin"] for p in found["players"]]
    assert origins == ["library"] * (found["total"] - 4) + ["open_data"] * 4
    assert "StatsBomb" in found["attribution"]
    first = found["players"][0]
    assert (first["origin"], first["season"], first["matches"]) == ("library", "2026/27", 2)


def test_search_and_values(demo, pool):
    found = players(demo.coach, search="can aydin 2026").json()
    (can,) = found["players"]
    assert (can["profile_id"], can["minutes"], can["competition"]) == (CAN, 180, None)
    # The same numbers as in the match pages.
    metrics = [
        demo.coach.get(f"/matches/{m}/metrics").json()["players"]["player-3"]
        for m in ("match-kadikoy", "match-moda")
    ]
    for name in ("passes", "progressive_passes", "shots", "shots_on_target", "goals"):
        assert can["totals"][name] == sum(m[name] for m in metrics), name
    assert can["totals"]["xg"] == pytest.approx(sum(m["xg"] for m in metrics), abs=0.011)
    assert can["totals"]["clearances"] is None  # the sample matches do not have them
    assert can["profile"]["passes"] == can["totals"]["passes"] / 2

    assert [p["profile_id"] for p in players(demo.coach, search="asa cup").json()["players"]] == [
        "sb-1",
        "sb-2",
        "sb-3",
        "sb-4",
    ]
    assert players(demo.coach, search="nobody").json()["players"] == []


def test_similar_players_of_the_pool(demo, pool):
    found = similar(demo.coach, "sb-1", k=1).json()
    assert found["player"]["profile_id"] == "sb-1"
    (best,) = found["similar"]
    assert (best["profile_id"], best["origin"]) == ("sb-2", "open_data")
    assert 0.9 < best["score"] < 1
    ids = [p["profile_id"] for p in similar(demo.coach, "sb-1", k=20).json()["similar"]]
    assert "sb-3" not in ids  # the same person in another season
    assert "sb-4" not in ids  # a woman, and the player is a man
    ids = [
        p["profile_id"]
        for p in similar(demo.coach, "sb-1", k=20, gender="female").json()["similar"]
    ]
    assert "sb-4" in ids
    assert "sb-2" not in ids


def test_similar_players_of_the_library(demo, pool):
    found = similar(demo.analyst).json()["similar"]
    assert len(found) == 5
    scores = [p["score"] for p in found]
    assert scores == sorted(scores, reverse=True)
    names = [p["name"] for p in found]
    assert "Can Aydın" not in names
    assert len(set(names)) == len(names)


def test_too_few_minutes(demo, pool):
    old = "season-2025:player-3"  # one match only
    (row,) = players(demo.coach, search="can aydın 2025").json()["players"]
    assert (row["profile_id"], row["minutes"], row["profile"]) == (old, 90, None)
    error(similar(demo.coach, old), 409, "profile_missing")


def test_unknown_minutes(demo, db, pool):
    db.execute(
        update(Appearance).where(Appearance.match_id == "match-moda").values(minutes_played=None)
    )
    db.commit()
    (row,) = players(demo.coach, search="can aydin 2026").json()["players"]
    assert (row["minutes"], row["profile"]) == (None, None)
    error(similar(demo.coach), 409, "profile_missing")


def test_who_may_search(demo, client, pool):
    for call in (players, similar):
        error(call(demo.player), 403, "forbidden")
        error(call(demo.stranger), 404, "team_not_found")
    error(client.get("/api/scouting/players", params=TEAM), 401, "invalid_token")
    error(similar(demo.coach, "nobody"), 404, "player_not_found")
    assert similar(demo.coach, k=0).status_code == 422


def test_players_of_other_teams_are_never_returned(demo, db, pool):
    """FR-33, NFR-02: the same players in the library of another team."""
    season = demo.stranger.post("/teams", json={"name": "Rivals", "season_label": "2026/27"}).json()
    rivals = db.scalar(select(Team).where(Team.name == "Rivals"))
    season_id = db.scalar(select(Season.season_id).filter_by(team_id=rivals.team_id))
    assert season
    db.execute(update(Match).where(Match.match_id == "match-moda").values(team_id=rivals.team_id))
    db.execute(update(Match).where(Match.match_id == "match-moda").values(season_id=season_id))
    db.add(Player(team_id=rivals.team_id, source="upload", source_player_id="x", name="Secret"))
    db.commit()
    theirs = {"team_id": rivals.team_id}
    own = demo.coach.get("/scouting/players", params={**TEAM, "search": "Moda Athletic"}).json()
    assert own["total"] == 0
    found = demo.stranger.get(
        "/scouting/players", params={**theirs, "search": "Moda Athletic"}
    ).json()
    assert found["total"] > 0
    error(similar(demo.coach, f"{season_id}:player-3"), 404, "player_not_found")
    error(demo.coach.get("/scouting/players", params=theirs), 404, "team_not_found")


def test_the_real_pool(demo):
    found = players(demo.coach, search="messi barcelona 2011/2012").json()["players"]
    assert found
    assert found[0]["gender"] == "male"
    result = similar(demo.coach, found[0]["profile_id"], k=5).json()
    assert len(result["similar"]) == 5
    assert all("Messi" not in p["name"] for p in result["similar"])
