import pytest

from tacticlens_ml import fetch
from tacticlens_ml.loaders import statsbomb
from tacticlens_ml.metrics import match_metrics
from tacticlens_ml.schema import BodyPart, EventType, SetPiece, ShotOutcome

HOME, AWAY = {"id": 1, "name": "Home"}, {"id": 2, "name": "Away"}
INFO = {
    "match_id": 7,
    "match_date": "2022-12-18",
    "competition": {"competition_name": "Cup"},
    "season": {"season_name": "2022"},
    "home_team": {"home_team_id": 1, "home_team_name": "Home"},
    "away_team": {"away_team_id": 2, "away_team_name": "Away"},
}


def raw(kind, team=HOME, player=10, time="00:00:10.500", period=1, **detail):
    return {
        "id": f"{kind}-{player}-{time}-{period}",
        "type": {"name": kind},
        "period": period,
        "timestamp": time,
        "team": team,
        "player": {"id": player, "name": f"Player {player}"},
        **detail,
    }


def named(name):
    return {"name": name}


def starting_eleven(team, players):
    record = raw("Starting XI", team, time="00:00:00.000")
    del record["player"]
    lineup = [{"player": {"id": p, "name": f"Player {p}"}} for p in players]
    return {**record, "id": f"xi-{team['id']}", "tactics": {"lineup": lineup}}


def test_pass():
    event = statsbomb.convert_event(
        raw(
            "Pass",
            location=[60, 40],
            **{"pass": {"end_location": [108, 0], "recipient": {"id": 11}, "body_part": named("Head")}},
        )
    )
    assert (event.type, event.completed, event.related_player_id) == (EventType.PASS, True, "11")
    assert (event.x, event.y) == (52.5, 34)
    assert (event.end_x, event.end_y) == (94, 0)  # StatsBomb's y = 0 is the left touchline
    assert event.seconds == 10.5
    assert event.body_part is BodyPart.HEAD


def test_unfinished_corner():
    detail = {"end_location": [110, 40], "outcome": named("Incomplete"), "type": named("Corner")}
    event = statsbomb.convert_event(raw("Pass", location=[120, 80], **{"pass": detail}))
    assert event.completed is False
    assert event.set_piece is SetPiece.CORNER


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        ("Goal", ShotOutcome.GOAL),
        ("Saved", ShotOutcome.SAVED),
        ("Saved Off Target", ShotOutcome.OFF_TARGET),
        ("Post", ShotOutcome.POST),
        ("Something new", ShotOutcome.OTHER),
    ],
)
def test_shot(outcome, expected):
    detail = {"end_location": [120, 40, 1], "outcome": named(outcome), "statsbomb_xg": 0.2}
    detail |= {"type": named("Open Play"), "body_part": named("Left Foot")}
    event = statsbomb.convert_event(raw("Shot", location=[108, 40], shot=detail))
    assert event.shot_outcome is expected
    assert (event.provider_xg, event.set_piece, event.body_part) == (0.2, None, BodyPart.LEFT_FOOT)


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        (raw("Duel", duel={"type": named("Tackle")}), EventType.TACKLE),
        (raw("Duel", duel={"type": named("Aerial Lost")}), EventType.AERIAL),
        (raw("Duel"), EventType.OTHER),
        (raw("Dribbled Past"), EventType.CHALLENGE),
        (raw("Own Goal Against"), EventType.OWN_GOAL),
        (raw("Own Goal For"), EventType.OTHER),
        (raw("Pressure"), EventType.OTHER),
    ],
)
def test_event_types(record, expected):
    assert statsbomb.convert_event(record).type is expected


def a_raw_match():
    return [
        starting_eleven(HOME, [10, 11]),
        starting_eleven(AWAY, [20]),
        raw("Pass", location=[60, 40], **{"pass": {"end_location": [70, 40]}}),
        raw("Bad Behaviour", AWAY, 20, "00:30:00.000", bad_behaviour={"card": named("Red Card")}),
        raw("Half End", time="00:46:00.000"),
        raw(
            "Substitution",
            player=11,
            time="00:10:00.000",
            period=2,
            substitution={"replacement": {"id": 12, "name": "Player 12"}},
        ),
        raw("Player Off", player=10, time="00:20:00.000", period=2),
        raw("Player On", player=10, time="00:22:00.000", period=2),
        raw("Half End", time="00:48:00.000", period=2),
    ]


def test_match_keeps_every_event_and_counts_minutes():
    records = a_raw_match()
    match = statsbomb.convert_match(records, INFO)
    assert match.source_event_count == len(match.events) == len(records)
    assert "StatsBomb" in match.attribution
    minutes = {p.player_id: p.minutes for p in match_metrics(match).players}
    assert minutes == {"10": 92, "11": 56, "12": 38, "20": 30}


def test_load(monkeypatch):
    files = {statsbomb.events_url(7): a_raw_match()}
    monkeypatch.setattr(statsbomb, "fetch_json", lambda url: files.get(url, [INFO]))
    assert statsbomb.load(7, 1, 2).home.name == "Home"
    with pytest.raises(LookupError, match="match 8"):
        statsbomb.load(8, 1, 2)


def test_fetch_downloads_once(monkeypatch, tmp_path):
    calls = []

    class Session:
        def get(self, url, timeout, stream):
            calls.append(url)
            return self

        def __enter__(self):
            return self

        def __exit__(self, *error):
            pass

        def iter_content(self, size):
            if self.broken:
                raise ConnectionError
            yield from (b'{"a"', b": 1}")

        broken = False

        def raise_for_status(self):
            pass

    monkeypatch.setenv("TACTICLENS_DATA_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(fetch, "_session", Session)
    fetch.prefetch(["https://example.org/a.json"])
    assert fetch.fetch_json("https://example.org/a.json") == {"a": 1}
    with fetch.fetch_file("https://example.org/a.json") as file:
        assert file.read() == b'{"a": 1}'
    assert len(calls) == 1

    monkeypatch.setattr(Session, "broken", True)
    with pytest.raises(ConnectionError):
        fetch.fetch_bytes("https://example.org/b.json")
    assert len(list((tmp_path / "cache").iterdir())) == 1  # nothing is left of the broken download
