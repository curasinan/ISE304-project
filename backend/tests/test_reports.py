import re
from io import BytesIO

import pytest
from pypdf import PdfReader
from sqlalchemy import update

from app.models import Event, Match, ReportMatch
from tests.conftest import error

KADIKOY = {"team_id": "team-itu", "type": "post_match", "match_id": "match-kadikoy"}
SCOUT = {"team_id": "team-itu", "type": "scouting", "opponent_name": "Kadıköy United"}


def create(user, body=KADIKOY):
    response = user.post("/reports", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def sentences(report):
    s = report["sections"]
    return [*s["summary"], *s["shots_and_xg"], *s["tactical_observations"]]


def test_post_match_report_has_the_numbers_of_the_api(demo):
    report = create(demo.coach)
    assert (report["title"], report["author"]) == ("ITU Football 2-1 Kadıköy United", "Murat Kaya")
    assert report["match_ids"] == ["match-kadikoy"]
    s = report["sections"]
    assert all(s[part] for part in ("summary", "key_metrics", "shots_and_xg"))
    assert s["tactical_observations"]
    assert s["columns"] == ["ITU Football", "Kadıköy United"]
    teams = demo.coach.get("/matches/match-kadikoy/metrics").json()["teams"]
    for row in s["key_metrics"]:
        assert row["values"] == [teams["home"][row["id"]], teams["away"][row["id"]]]
    assert len(s["shots"]) == 25


def test_every_number_in_the_text_is_a_computed_value(demo):
    metrics = demo.coach.get("/matches/match-kadikoy/metrics").json()
    shots = demo.coach.get("/matches/match-kadikoy/shots").json()
    allowed = {2, 1, 6, 2026}  # the score and the date
    for values in (*metrics["teams"].values(), *metrics["players"].values()):
        allowed.update(v for v in values.values() if v is not None)
    for side in ("home", "away"):
        for period in (1, 2):
            half = [s["xg"] for s in shots if (s["side"], s["period"]) == (side, period)]
            allowed.add(round(sum(half), 2))
    allowed.update(x for s in shots for x in (s["minute"], s["xg"]))
    found = [
        float(n) for n in re.findall(r"\d+(?:\.\d+)?", " ".join(sentences(create(demo.coach))))
    ]
    assert len(found) > 20
    assert set(found) <= {float(v) for v in allowed}


def test_the_text_names_the_right_team(demo):
    text = " ".join(sentences(create(demo.coach)))
    assert "ITU Football beat Kadıköy United 2-1 on 06 December 2026." in text
    assert "ITU Football pressed more intensively: PPDA 9.8 against 13.4" in text
    assert "Kadıköy United created 0.38 xG in the first half and 2.1 in the second." in text
    assert "Kadıköy United scored fewer goals than its chances: 1 from 2.48 xG." in text
    assert "Best chance of Kadıköy United: Efe Gür, minute 63, xG 0.48 (goal)." in text


@pytest.mark.parametrize(
    ("score", "text"),
    [
        ((0, 0), "ITU Football and Kadıköy United drew 0-0"),
        ((1, 3), "Kadıköy United beat ITU Football 3-1"),
    ],
)
def test_other_results(demo, db, score, text):
    db.execute(update(Match).values(home_score=score[0], away_score=score[1]))
    db.commit()
    assert sentences(create(demo.coach))[0].startswith(text)


def test_a_match_without_xg_says_so(demo):
    report = create(demo.coach, {**KADIKOY, "match_id": "match-moda"})
    text = " ".join(sentences(report))
    assert "The xG values of this match are not complete yet." in text
    assert "xG not available" in text
    assert "None" not in text
    pdf = demo.coach.get(f"/reports/{report['report_id']}/pdf")
    assert "not available" in PdfReader(BytesIO(pdf.content)).pages[0].extract_text()


def test_a_match_without_any_event(demo, db):
    db.query(Event).delete()
    db.commit()
    report = create(demo.coach)
    assert report["sections"]["shots"] == []
    assert demo.coach.get(f"/reports/{report['report_id']}/pdf").status_code == 200


def test_scouting_report(demo):
    report = create(demo.analyst, {**SCOUT, "opponent_name": "kadıköy UNITED"})
    assert report["title"] == "Kadıköy United"
    s = report["sections"]
    away = demo.coach.get("/matches/match-kadikoy/metrics").json()["teams"]["away"]
    assert {r["id"]: r["values"] for r in s["key_metrics"]} == {k: [v] for k, v in away.items()}
    text = " ".join(sentences(report))
    assert "uses 1 match of Kadıköy United" in text
    assert "0 won, 0 drawn, 1 lost" in text
    assert "Danger in front of goal: Efe Gür, 1.11 xG in total." in text
    assert len(s["shots"]) == 11


def test_scouting_averages_several_matches(demo, db):
    match = Match.match_id == "match-moda"
    db.execute(update(Match).where(match).values(home_team="Kadıköy United"))
    db.commit()
    report = create(demo.coach, SCOUT)
    assert report["match_ids"] == ["match-kadikoy", "match-moda"]
    values = {r["id"]: r["values"][0] for r in report["sections"]["key_metrics"]}
    assert (values["shots"], values["goals"]) == (7, 0.5)  # 11 and 3 shots, 1 and 0 goals
    assert values["xg"] == 2.48  # the match without xG does not count as zero
    text = " ".join(sentences(report))
    assert "22 November 2026 to 06 December 2026" in text
    assert "0 won, 0 drawn, 2 lost" in text
    assert "left out of the xG" in text


def test_opponents_of_the_library(demo):
    assert demo.coach.get("/teams/team-itu/opponents").json() == [
        {"name": "Galata Rovers", "matches": 1},
        {"name": "Kadıköy United", "matches": 1},
        {"name": "Moda Athletic", "matches": 1},
    ]
    error(demo.player.get("/teams/team-itu/opponents"), 403, "forbidden")


def test_requests_that_cannot_work(demo):
    unknown = demo.coach.post("/reports", json={**SCOUT, "opponent_name": "Nobody FC"})
    error(unknown, 409, "no_matches_of_opponent", "opponent_name")
    no_match = demo.coach.post("/reports", json={**KADIKOY, "match_id": "nothing"})
    error(no_match, 404, "match_not_found", "match_id")
    missing = demo.coach.post("/reports", json={"team_id": "team-itu", "type": "post_match"})
    error(missing, 422, "invalid_input")


def test_matches_of_another_team_are_not_used(demo):
    rivals = {"name": "Rivals", "season_label": "2026/27"}
    team_id = demo.stranger.post("/teams", json=rivals).json()["team_id"]
    match = demo.stranger.post("/reports", json={**KADIKOY, "team_id": team_id})
    error(match, 404, "match_not_found", "match_id")
    scout = demo.stranger.post("/reports", json={**SCOUT, "team_id": team_id})
    error(scout, 409, "no_matches_of_opponent", "opponent_name")
    error(demo.stranger.post("/reports", json=KADIKOY), 404, "team_not_found")


def test_pdf(demo):
    report = create(demo.coach)
    response = demo.coach.get(f"/reports/{report['report_id']}/pdf")
    assert response.headers["content-type"] == "application/pdf"
    assert re.fullmatch(
        r'attachment; filename="tacticlens-post-match-\d{4}-\d\d-\d\d\.pdf"',
        response.headers["content-disposition"],
    )
    pages = PdfReader(BytesIO(response.content)).pages
    text = " ".join(" ".join(p.extract_text() for p in pages).split())
    for heading in ("Summary", "Key metrics", "Shots and xG", "Tactical observations"):
        assert heading in text
    for line in sentences(report):
        assert line in text
    for row in report["sections"]["key_metrics"]:
        assert f"{row['name']} {row['values'][0]:g}{row['unit']}" in text


def test_only_shared_reports_reach_the_players(demo, client):
    path = f"/reports/{create(demo.coach)['report_id']}"
    create(demo.analyst, SCOUT)

    def seen(user):
        return [r["title"] for r in user.get("/reports?team_id=team-itu").json()]

    assert seen(demo.analyst) == ["Kadıköy United", "ITU Football 2-1 Kadıköy United"]
    assert seen(demo.player) == []
    for view in (path, path + "/pdf"):
        error(demo.player.get(view), 404, "report_not_found")
        error(demo.stranger.get(view), 404, "report_not_found")
        error(client.get("/api" + view), 401, "invalid_token")

    share = {"shared_with_players": True}
    error(demo.analyst.patch(path, json=share), 403, "forbidden")
    assert demo.coach.patch(path, json=share).json()["shared_with_players"] is True
    assert seen(demo.player) == ["ITU Football 2-1 Kadıköy United"]
    assert demo.player.get(path + "/pdf").status_code == 200
    error(demo.player.patch(path, json=share), 403, "forbidden")
    error(demo.player.delete(path), 403, "forbidden")
    error(demo.player.post("/reports", json=KADIKOY), 403, "forbidden")

    demo.coach.patch(path, json={"shared_with_players": False})
    error(demo.player.get(path), 404, "report_not_found")


def test_a_report_outlives_its_match_and_can_be_deleted(demo, db):
    path = f"/reports/{create(demo.coach)['report_id']}"
    demo.coach.delete("/matches/match-kadikoy")
    assert demo.coach.get(path).json()["match_ids"] == []
    assert demo.coach.get(path + "/pdf").status_code == 200
    error(demo.analyst.delete(path), 403, "forbidden")
    assert demo.coach.delete(path).status_code == 204
    error(demo.coach.get(path), 404, "report_not_found")
    assert db.query(ReportMatch).count() == 0
