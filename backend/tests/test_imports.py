import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
import requests
from kombu.exceptions import OperationalError
from sqlalchemy import func, select, update

from app import catalogue, importing
from app.catalogue import LineUpEntry, Offer
from app.importing import MAX_ATTEMPTS, run_attempt
from app.models import Appearance, Event, ImportJob, Match, MetricResult, Player, now
from tacticlens_ml.schema import EventType, SetPiece, ShotOutcome
from tacticlens_ml.template import template_csv, template_json
from tests.conftest import error
from tests.ml.builders import a_match, a_pass, a_shot, event

FINAL = Offer(
    "77", "World Cup", "2022", date(2022, 12, 18), "Team A", "Atlético B", 3, 0, {"match_id": 77}
)
OLDER = FINAL._replace(source_match_id="76", match_date=date(2018, 7, 15), season="2018")
DATELESS = FINAL._replace(source_match_id="1", match_date=None, season=None)
TARGET = {"team_id": "team-itu", "season_id": "season-2026"}
REQUEST = {**TARGET, "source": "statsbomb", "source_match_id": "77"}
FORM = {**TARGET, "home_team": "Home FC", "away_team": "Away FC", "match_date": "2026-12-20"}


def the_match():
    return a_match(
        a_pass("A", seconds=5, related_player_id="B1", set_piece=SetPiece.KICK_OFF),
        a_pass("A", x=65, end_x=80, end_y=34, seconds=70, period=2),
        a_pass("B", completed=False, seconds=2760),
        a_shot("A", outcome=ShotOutcome.GOAL, seconds=61),
        a_shot("A", outcome=ShotOutcome.OTHER, set_piece=SetPiece.THROW_IN),
        a_shot("A", outcome=ShotOutcome.GOAL, period=5, set_piece=SetPiece.PENALTY),
        event(EventType.OWN_GOAL, "B", x=5.0, y=34.0),
        event(EventType.SUBSTITUTION, "A", period=2, seconds=600, related_player_id="B1"),
        event(EventType.OTHER, "A", x=50.0, y=30.0),
    )


@pytest.fixture
def source(monkeypatch):
    """An open data source with three matches. `load` can be replaced to make it fail."""
    fake = SimpleNamespace(
        offers=lambda: [OLDER, FINAL, DATELESS],
        load=lambda _: the_match(),
        line_up=lambda _: {"A1": LineUpEntry("GK", 23)},
    )
    entry = catalogue.Source(
        "Data by the test",
        lambda: fake.offers(),
        lambda params: fake.load(params),
        lambda params: fake.line_up(params),
    )
    monkeypatch.setitem(catalogue.SOURCES, "statsbomb", entry)
    catalogue._offers.cache_clear()
    yield fake
    catalogue._offers.cache_clear()


@pytest.fixture
def queue(monkeypatch):
    sent = []
    monkeypatch.setattr("app.routers.imports.enqueue", lambda _url, job_id: sent.append(job_id))
    return sent


@pytest.fixture
def work(app, queue):
    """Runs the oldest job of the queue once, as the worker does."""
    return lambda: run_attempt(app.state.engine, queue[-1])


def start(user, **changes):
    response = user.post("/imports", json={**REQUEST, **changes})
    assert response.status_code == 202, response.text
    return response.json()


def upload(user, content=None, name="match.csv", **changes):
    content = template_csv() if content is None else content
    return user.post("/imports/upload", data={**FORM, **changes}, files={"file": (name, content)})


def job(user, started):
    return user.get(f"/imports/{started['job_id']}").json()


# --- the list of a source


def offers(user, **params):
    params = {"team_id": "team-itu", **params}
    return user.get("/import-sources/statsbomb/matches", params=params)


def test_the_newest_matches_come_first(demo, source):
    found = offers(demo.analyst).json()
    assert (found["attribution"], found["total"]) == ("Data by the test", 3)
    assert [m["source_match_id"] for m in found["matches"]] == ["77", "76", "1"]
    assert found["matches"][0] == {
        "source_match_id": "77",
        "competition": "World Cup",
        "season": "2022",
        "match_date": "2022-12-18",
        "home_team": "Team A",
        "away_team": "Atlético B",
        "home_score": 3,
        "away_score": 0,
        "match_id": None,
    }


@pytest.mark.parametrize(
    ("text", "ids"),
    [
        ("2018 cup", ["76"]),
        ("ATLETICO 2022-12", ["77"]),
        ("cup nobody", []),
        ("  ", ["77", "76", "1"]),
    ],
)
def test_search(demo, source, text, ids):
    assert [m["source_match_id"] for m in offers(demo.coach, search=text).json()["matches"]] == ids


def test_search_knows_the_turkish_letters():
    assert catalogue._plain("KADIKÖY") == catalogue._plain("kadıköy") == catalogue._plain("Kadiköy")


def test_a_long_list_is_cut_and_counted(demo, source):
    source.offers = lambda: [FINAL._replace(source_match_id=str(n)) for n in range(60)]
    found = offers(demo.coach).json()
    assert (found["total"], len(found["matches"])) == (60, 50)


def test_a_source_that_is_away_is_asked_again(demo, source):
    good = source.offers

    def away():
        raise requests.ConnectionError

    source.offers = away
    error(offers(demo.coach), 502, "source_unavailable")
    error(demo.coach.post("/imports", json=REQUEST), 502, "source_unavailable")
    source.offers = good
    assert offers(demo.coach).json()["total"] == 3


# --- who may import


def test_only_staff_of_the_team_imports(demo, client, source, queue):
    started = start(demo.analyst)
    path = f"/imports/{started['job_id']}"
    for user, status, code in (
        (demo.player, 403, "forbidden"),
        (demo.stranger, 404, "team_not_found"),
    ):
        error(offers(user), status, code)
        error(user.post("/imports", json=REQUEST), status, code)
        error(upload(user), status, code)
        error(user.get("/imports?team_id=team-itu"), status, code)
    error(demo.player.get(path), 403, "forbidden")
    error(demo.player.post(path + "/retry"), 403, "forbidden")
    error(demo.stranger.get(path), 404, "job_not_found")
    error(demo.stranger.post(path + "/retry"), 404, "job_not_found")
    error(client.post("/api/imports", json=REQUEST), 401, "invalid_token")
    assert len(queue) == 1


def test_a_season_of_another_team_is_refused(demo, source, queue):
    team = {"name": "Rivals", "season_label": "2026/27"}
    season_id = demo.stranger.post("/teams", json=team).json()["seasons"][0]["season_id"]
    wrong = {**REQUEST, "season_id": season_id}
    error(demo.coach.post("/imports", json=wrong), 404, "season_not_found", "season_id")
    error(upload(demo.coach, season_id=season_id), 404, "season_not_found", "season_id")
    assert queue == []


# --- an import from start to end


def test_a_match_goes_from_the_source_to_the_library(demo, db, source, queue, work):
    started = start(demo.coach)
    assert queue == [started["job_id"]]
    assert (started["status"], started["attempts"], started["match_id"]) == ("queued", 0, None)
    assert (started["title"], started["requested_by"]) == ("Team A - Atlético B", "Murat Kaya")

    assert work() is False
    done = job(demo.coach, started)
    assert (done["status"], done["attempts"], done["can_retry"]) == ("succeeded", 1, False)
    path = f"/matches/{done['match_id']}"
    match = demo.coach.get(path).json()
    # One goal and one own goal; the penalty shoot-out does not count.
    assert (match["home_score"], match["away_score"]) == (2, 0)
    assert (match["match_date"], match["source"]) == ("2022-12-18", "statsbomb")
    assert match["match_id"] in [
        m["match_id"] for m in demo.player.get("/matches?season_id=season-2026").json()
    ]
    first, second = match["players"]
    assert (first["name"], first["position"], first["shirt_number"]) == ("Ann", "GK", 23)
    assert (second["name"], second["position"], second["shirt_number"]) == ("Bea", "-", None)

    # Every event of the source is stored, and the metrics are there before anybody asks.
    events = select(func.count()).select_from(Event).filter_by(match_id=done["match_id"])
    assert db.scalar(events) == 9
    assert db.query(MetricResult).filter_by(match_id=done["match_id"]).count() == 1
    metrics = demo.coach.get(path + "/metrics").json()
    home = metrics["teams"]["home"]
    assert (home["goals"], home["shots"], home["progressive_passes"]) == (2, 2, 1)
    assert metrics["players"][first["player_id"]]["goals"] == 1
    assert metrics["players"][first["player_id"]]["minutes"] == 90
    assert metrics["players"][second["player_id"]]["minutes"] is None


def test_what_the_pitch_shows_of_an_imported_match(demo, source, queue, work):
    started = start(demo.coach)
    work()
    path = f"/matches/{job(demo.coach, started)['match_id']}"
    shots = demo.coach.get(path + "/shots").json()
    assert [(s["minute"], s["outcome"], s["situation"], s["body_part"]) for s in shots] == [
        (1, "off_target", "other", "other"),
        (2, "goal", "open_play", "other"),
    ]
    assert all(0 < s["xg"] < 1 for s in shots)
    # Neither the substitution nor an event of the type "other" is an action.
    assert demo.coach.get(path + "/heatmap?side=home").json()["events"] == 4
    network = demo.coach.get(path + "/pass-network?side=home&until_substitution=true").json()
    assert network["first_substitution"] == 56
    away = demo.coach.get(path + "/pass-network?side=away").json()
    assert away["first_substitution"] is None


def test_a_match_is_imported_once(demo, source, queue, work):
    started = start(demo.coach)
    again = demo.coach.post("/imports", json=REQUEST)
    assert again.status_code == 409
    assert (again.json()["code"], again.json()["job_id"]) == ("import_running", started["job_id"])
    work()
    match_id = job(demo.coach, started)["match_id"]
    again = demo.coach.post("/imports", json=REQUEST)
    assert again.status_code == 409
    assert (again.json()["code"], again.json()["match_id"]) == ("match_exists", match_id)
    assert offers(demo.coach).json()["matches"][0]["match_id"] == match_id

    demo.coach.delete(f"/matches/{match_id}")
    assert job(demo.coach, started)["match_id"] is None
    start(demo.coach)
    assert len(queue) == 2


def test_two_matches_share_their_players(demo, db, source, queue, work):
    for source_match_id in ("77", "76"):
        start(demo.coach, source_match_id=source_match_id)
        work()
    assert db.query(Player).filter_by(source="test").count() == 2
    assert db.query(Appearance).join(Player).filter(Player.source == "test").count() == 4


def test_a_match_without_a_date_needs_one(demo, source, queue, work):
    without = demo.coach.post("/imports", json={**REQUEST, "source_match_id": "1"})
    error(without, 422, "invalid_input", "match_date")
    started = start(demo.coach, source_match_id="1", match_date="2026-10-01")
    work()
    match_id = job(demo.coach, started)["match_id"]
    assert demo.coach.get(f"/matches/{match_id}").json()["match_date"] == "2026-10-01"


def test_an_unknown_match(demo, source, queue):
    wrong = demo.coach.post("/imports", json={**REQUEST, "source_match_id": "0"})
    error(wrong, 404, "source_match_not_found", "source_match_id")
    error(
        demo.coach.post("/imports", json={**REQUEST, "source": "other"}),
        422,
        "invalid_input",
        "source",
    )


# --- failures (FR-08, NFR-10)


def matches_of(db, source_match_id="77"):
    return db.query(Match).filter_by(source_match_id=source_match_id).count()


@pytest.mark.parametrize(
    ("problem", "reason"),
    [
        (requests.ConnectionError("secret address"), "The data source could not be reached."),
        (
            ValueError("secret detail"),
            "The data of this match are incomplete or have an unknown format.",
        ),
        (RuntimeError("secret detail"), "Something went wrong while the match was stored."),
    ],
)
def test_a_job_fails_after_the_last_attempt_and_can_be_started_again(
    demo, db, source, queue, work, problem, reason
):
    good = source.load

    def fail(_):
        raise problem

    source.load = fail
    started = start(demo.coach)
    for attempt in range(1, MAX_ATTEMPTS):
        assert work() is True
        waiting = job(demo.coach, started)
        assert (waiting["status"], waiting["attempts"]) == ("queued", attempt)
        assert waiting["error_message"] == reason
    assert work() is False
    failed = job(demo.coach, started)
    assert (failed["status"], failed["attempts"], failed["can_retry"]) == ("failed", 3, True)
    assert failed["error_message"] == reason
    assert work() is False  # delivered twice: nothing happens
    assert matches_of(db) == 0

    source.load = good
    again = demo.coach.post(f"/imports/{started['job_id']}/retry")
    assert again.status_code == 202
    assert (again.json()["status"], again.json()["attempts"]) == ("queued", 0)
    assert again.json()["error_message"] is None
    work()
    assert job(demo.coach, started)["status"] == "succeeded"
    error(demo.coach.post(f"/imports/{started['job_id']}/retry"), 409, "not_retryable")


def test_a_failure_in_the_middle_leaves_nothing_behind(demo, db, source, queue, work, monkeypatch):
    def fail(*_):
        raise RuntimeError

    monkeypatch.setattr(importing, "_event", fail)
    start(demo.coach)
    assert work() is True
    assert matches_of(db) == 0
    assert db.query(Player).filter_by(source="test").count() == 0


def test_a_worker_that_dies_every_time_does_not_run_for_ever(demo, db, source, queue, work):
    started = start(demo.coach)
    db.execute(update(ImportJob).values(status="running", attempts=MAX_ATTEMPTS))
    db.commit()
    assert work() is False
    failed = job(demo.coach, started)
    assert (failed["status"], failed["can_retry"]) == ("failed", True)
    assert failed["error_message"] == "The import stopped unexpectedly."


def test_the_next_worker_takes_over(demo, db, source, queue, work):
    started = start(demo.coach)
    db.execute(update(ImportJob).values(status="running", attempts=1))
    db.commit()
    work()
    done = job(demo.coach, started)
    assert (done["status"], done["attempts"]) == ("succeeded", 2)


def test_a_job_that_got_lost_can_be_started_again(demo, db, source, queue):
    started = start(demo.coach)
    path = f"/imports/{started['job_id']}/retry"
    error(demo.coach.post(path), 409, "not_retryable")
    db.execute(update(ImportJob).values(updated_at=now() - timedelta(hours=1)))
    db.commit()
    assert job(demo.coach, started)["can_retry"] is True
    assert demo.coach.post(path).status_code == 202
    assert queue == [started["job_id"]] * 2


def test_the_same_match_through_two_jobs(app, demo, db, source, queue):
    first = start(demo.coach)
    db.execute(update(ImportJob).values(updated_at=now() - timedelta(hours=1)))
    db.commit()
    second = start(demo.coach)
    for job_id in queue:
        assert run_attempt(app.state.engine, job_id) is False
    a, b = job(demo.coach, first), job(demo.coach, second)
    assert a["status"] == b["status"] == "succeeded"
    assert a["match_id"] == b["match_id"]
    assert matches_of(db) == 1


def test_metrics_that_fail_do_not_cost_the_match(demo, source, queue, work, monkeypatch):
    def fail(*_):
        raise RuntimeError

    monkeypatch.setattr(importing, "match_metrics", fail)
    started = start(demo.coach)
    assert work() is False
    match_id = job(demo.coach, started)["match_id"]
    assert demo.coach.get(f"/matches/{match_id}/metrics").status_code == 200


def test_without_the_queue_no_job_is_left_waiting(demo, db, source, queue, work, monkeypatch):
    source.load = lambda _: 1 / 0
    failed = start(demo.coach)
    while work():
        pass

    def away(*_):
        raise OperationalError

    monkeypatch.setattr("app.routers.imports.enqueue", away)
    error(
        demo.coach.post("/imports", json={**REQUEST, "source_match_id": "76"}),
        503,
        "queue_unavailable",
    )
    assert len(demo.coach.get("/imports?team_id=team-itu").json()) == 1
    error(demo.coach.post(f"/imports/{failed['job_id']}/retry"), 503, "queue_unavailable")
    assert job(demo.coach, failed)["can_retry"] is True


def test_without_an_address_of_the_queue(app, demo, source, settings):
    app.state.settings = settings.model_copy(update={"redis_url": ""})
    error(demo.coach.post("/imports", json=REQUEST), 503, "queue_unavailable")


def test_an_unknown_job_is_ignored(app):
    assert run_attempt(app.state.engine, "nothing") is False


# --- files (FR-07, UC-05)


@pytest.mark.parametrize(
    ("content", "name"), [(template_csv(), "a.CSV"), (template_json(), "b.json")]
)
def test_the_template_itself_can_be_uploaded(demo, db, queue, work, content, name):
    response = upload(demo.coach, content, name)
    assert response.status_code == 202, response.text
    assert db.scalar(select(ImportJob.file)) is not None
    work()
    done = job(demo.coach, response.json())
    assert (done["status"], done["source"], done["title"]) == (
        "succeeded",
        "upload",
        "Home FC - Away FC",
    )
    match = demo.coach.get(f"/matches/{done['match_id']}").json()
    assert (match["match_date"], match["source"]) == ("2026-12-20", "upload")
    assert (match["home_score"], match["away_score"]) == (0, 0)
    assert "Player 10" in [p["name"] for p in match["players"]]
    # The file is only kept until the match is stored.
    assert db.scalar(select(ImportJob.file).execution_options(populate_existing=True)) is None


def test_the_same_file_again(demo, queue, work):
    done = upload(demo.coach).json()
    error_body = upload(demo.coach).json()
    assert (error_body["code"], error_body["job_id"]) == ("import_running", done["job_id"])
    work()
    assert upload(demo.coach).json()["code"] == "match_exists"
    assert upload(demo.coach, match_date="2026-12-21").status_code == 202  # another match


def test_a_player_of_a_file_is_the_same_at_home_and_away(demo, db, queue, work):
    upload(demo.coach)
    work()
    before = db.query(Player).filter_by(source="upload").count()
    upload(demo.coach, home_team="Away FC", away_team="Home FC")
    work()
    assert db.query(Player).filter_by(source="upload").count() == before


def test_every_mistake_is_named_with_its_row_and_field(demo, db, queue):
    lines = template_csv().splitlines()
    lines[2] = lines[2].replace("tackle", "takle")
    lines[3] = lines[3].replace("94.0", "130")
    response = upload(demo.coach, "\n".join(lines))
    assert response.status_code == 422
    body = response.json()
    assert (body["code"], body["field"]) == ("invalid_file", "file")
    assert body["message"] == "The file has 2 problems. Nothing was imported."
    assert [(i["row"], i["field"]) for i in body["issues"]] == [(3, "type"), (4, "x")]
    assert "130 is outside 0 to 105" in body["issues"][1]["message"]
    assert queue == []
    assert db.query(ImportJob).count() == 0


@pytest.mark.parametrize(
    ("content", "name"), [("x", "match.pdf"), ("", "match.csv"), ("{", "match.json")]
)
def test_files_of_the_wrong_kind(demo, queue, content, name):
    body = upload(demo.coach, content, name).json()
    assert body["code"] == "invalid_file"
    assert len(body["issues"]) == 1


def test_a_file_that_is_too_large(demo, queue, monkeypatch):
    monkeypatch.setattr("app.routers.imports.MAX_BYTES", len(template_csv()))
    assert upload(demo.coach).status_code == 202
    error(upload(demo.coach, template_csv() + "\n"), 413, "file_too_large", "file")


def test_a_file_with_more_events_than_a_match_can_have(demo, queue, monkeypatch):
    monkeypatch.setattr("app.routers.imports.MAX_EVENTS", 3)
    body = upload(demo.coach).json()
    assert body["issues"][0]["message"] == "4 events, a match can have at most 3"


def test_what_is_missing_in_the_form(demo, queue):
    error(upload(demo.coach, match_date="yesterday"), 422, "invalid_input", "match_date")
    error(upload(demo.coach, home_team=""), 422, "invalid_input", "home_team")
    # Another name than in the file is a mistake of the file.
    assert upload(demo.coach, home_team="Home").json()["code"] == "invalid_file"


def test_the_templates_need_no_login(client):
    for ending, content in (("csv", template_csv()), ("json", template_json())):
        response = client.get(f"/api/imports/template.{ending}")
        assert response.text == content
        assert f'filename="tacticlens-template.{ending}"' in response.headers["content-disposition"]


# --- the real sources, with small files


def test_statsbomb_matches_and_line_ups(monkeypatch):
    match = {
        "match_id": 5,
        "match_date": "2020-01-02",
        "competition": {"competition_name": "Cup"},
        "season": {"season_name": "2020"},
        "home_team": {"home_team_name": "H"},
        "away_team": {"away_team_name": "A"},
        "home_score": 1,
        "away_score": 2,
    }
    places = [("Goalkeeper", 1), ("Right Center Back", 4), (None, 9)]
    files = {
        "competitions.json": [{"competition_id": 7, "season_id": 8}],
        "7/8.json": [match],
        "lineups/5.json": [
            {
                "lineup": [
                    {
                        "player_id": number,
                        "jersey_number": number,
                        "positions": [{"position": name}] if name else [],
                    }
                    for name, number in places
                ]
            }
        ],
    }

    def fetch(url):
        return json.loads(json.dumps(next(v for k, v in files.items() if url.endswith(k))))

    monkeypatch.setattr("tacticlens_ml.loaders.statsbomb.fetch_json", fetch)
    monkeypatch.setattr(catalogue, "fetch_json", fetch)
    (offer,) = catalogue._statsbomb_offers()
    assert offer[:8] == ("5", "Cup", "2020", date(2020, 1, 2), "H", "A", 1, 2)
    assert offer.params == {"match_id": 5, "competition_id": 7, "season_id": 8}
    assert catalogue._statsbomb_line_up(offer.params) == {
        "1": ("GK", 1),
        "4": ("RCB", 4),
        "9": (None, 9),
    }


def test_idsse_matches_and_line_ups(monkeypatch):
    from tests.ml.test_idsse import META

    monkeypatch.setattr(catalogue, "fetch_bytes", lambda _url: META)
    found = catalogue._idsse_offers()
    assert len(found) == 7
    assert found[0][1:8] == ("Bundesliga", "2022/2023", date(2023, 5, 27), "Home", "Away", 1, 0)
    line_up = catalogue._idsse_line_up(found[0].params)
    assert line_up["P2"].shirt_number == 2


def test_metrica_matches():
    assert [o.params for o in catalogue._metrica_offers()] == [{"game": n} for n in (1, 2, 3)]
