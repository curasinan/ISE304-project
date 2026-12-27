"""The metrics of the backend behind the four tools (scenarios AS-02, AS-11, AS-17).

The backend is played by a function that answers the HTTP requests. Its answers have the shape
of the metrics API (docs/contracts.md, section 3); no file of ``backend/`` is read.
"""

import re
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from support.assistant_factory import ask, make_assistant
from tacticlens_ai.assistant import Forbidden
from tacticlens_ai.auth import AuthContext, Membership
from tacticlens_ai.auth.base import Season
from tacticlens_ai.settings import Settings
from tacticlens_ai.tools import MetricsUnavailable, load_metrics_provider
from tacticlens_ai.tools.backend import BackendMetricsProvider
from tacticlens_ai.tools.fake import (
    _PLAYER,
    _SHOTS,
    _TEAM_METRICS,
    NOT_AVAILABLE,
    FakeMetricsProvider,
)
from tacticlens_ai.tools.schemas import (
    CompareTeamsInput,
    PlayerSummaryInput,
    ShotsInput,
    TeamMetricsInput,
    ToolOutput,
)

BACKEND = "http://backend.test:8000"
TOKEN = "header.claims.signature"  # noqa: S105
MATCH = "match-moda"
SCOPE = {"match_id": MATCH, "team_id": "team-itu"}

HOME = {"possession": 55.3, "passes": 557, "passing_accuracy": 80.3, "progressive_passes": 63}
HOME |= {"shots": 11, "shots_on_target": 4, "goals": 1, "xg": 2.48, "ppda": 9.9, "field_tilt": 59.3}
AWAY = {"possession": 44.7, "passes": 451, "passing_accuracy": 82.7, "progressive_passes": 55}
AWAY |= {"shots": 6, "shots_on_target": 2, "goals": 2, "xg": 1.62, "ppda": 13.4, "field_tilt": 40.7}
KEEPER = {"minutes": 90, "passes": 24, "passing_accuracy": 79.2, "progressive_passes": 3}
KEEPER |= {"shots": 0, "shots_on_target": 0, "goals": 0, "xg": 0}
STRIKER = {**KEEPER, "minutes": 67, "shots": 4, "shots_on_target": 2, "goals": 2, "xg": 0.92}

Handler = Callable[[httpx.Request], httpx.Response]


def member(team_id: str = "team-itu", name: str | None = "ITU Football", *seasons: str) -> Any:
    return Membership(
        team_id=team_id,
        role="coach",
        team_name=name,
        seasons=tuple(Season(season_id=season) for season in seasons or ("s-2025", "s-2026")),
    )


def user(*memberships: Membership, token: str | None = TOKEN) -> AuthContext:
    return AuthContext(
        user_id="user-murat",
        memberships=memberships or (member(),),
        token=None if token is None else SecretStr(token),
    )


COACH = user()


class Backend:
    """A small backend: the matches of each season, and the metrics of one match."""

    def __init__(self, home: str = "Moda Athletic", away: str = "ITU Football") -> None:
        self.asked: list[httpx.Request] = []
        played = {**self.listed(MATCH), "home_team": home, "away_team": away}
        # The newest one comes first.
        self.seasons = {
            "s-2025": [self.listed("match-old")],
            "s-2026": [self.listed("match-new"), played],
        }
        self.metrics: Any = {
            "teams": {"home": dict(HOME), "away": dict(AWAY)},
            "players": {"p-1": dict(KEEPER), "p-2": dict(STRIKER)},
        }
        self.players: Any = [
            {"player_id": "p-1", "name": "Serkan Acar", "side": "home", "position": "GK"},
            {"player_id": "p-2", "name": "Emre Şahin", "side": "away", "position": "ST"},
        ]
        self.instead: dict[str, httpx.Response | Exception] = {}  # path -> what happens there

    @staticmethod
    def listed(match_id: str) -> dict[str, Any]:
        teams = {"home_team": "Moda Athletic", "away_team": "ITU Football"}
        return {"match_id": match_id, "match_date": "2026-11-22", **teams, "home_score": 1}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        path = request.url.path
        if (instead := self.instead.get(path)) is not None:
            if isinstance(instead, Exception):
                raise instead
            return instead
        if path == "/api/matches":
            return httpx.Response(200, json=self.seasons.get(request.url.params["season_id"], []))
        if path == f"/api/matches/{MATCH}/metrics":
            return httpx.Response(200, json=self.metrics)
        if path == f"/api/matches/{MATCH}":
            return httpx.Response(200, json={**self.listed(MATCH), "players": self.players})
        return httpx.Response(404, json={"code": "match_not_found", "message": "?"})


def provider(backend: Handler) -> BackendMetricsProvider:
    return BackendMetricsProvider(BACKEND, transport=httpx.MockTransport(backend))


Call = Callable[[Any, AuthContext], Awaitable[ToolOutput]]
TOOLS: dict[str, Call] = {
    "team_metrics own": lambda p, u: p.team_metrics(TeamMetricsInput(**SCOPE, team="own"), u),
    "team_metrics opponent": lambda p, u: p.team_metrics(
        TeamMetricsInput(**SCOPE, team="opponent"), u
    ),
    "shots own": lambda p, u: p.shots(ShotsInput(**SCOPE, team="own"), u),
    "shots opponent": lambda p, u: p.shots(ShotsInput(**SCOPE, team="opponent"), u),
    "compare_teams": lambda p, u: p.compare_teams(CompareTeamsInput(**SCOPE), u),
    "player_summary": lambda p, u: p.player_summary(
        PlayerSummaryInput(**SCOPE, player="emre sahin"), u
    ),
    "player_summary opponent": lambda p, u: p.player_summary(
        PlayerSummaryInput(**SCOPE, player="Acar"), u
    ),
    "player_summary unknown": lambda p, u: p.player_summary(
        PlayerSummaryInput(**SCOPE, player="Nobody"), u
    ),
}
every_tool = pytest.mark.parametrize("call", TOOLS.values(), ids=TOOLS.keys())


def picked(values: dict[str, Any], *names: str) -> dict[str, Any]:
    return {name: values[name] for name in names}


def sample(own: str, opponent: str, own_side: dict, other_side: dict, players: dict) -> dict:
    """The same match in the format of the sample data."""

    def team(name: str, values: dict) -> dict:
        shown = ("minutes", "passes", "progressive_passes", "shots", "goals", "xg")
        return {
            "name": name,
            "metrics": picked(values, "possession", "passing_accuracy", "ppda", "field_tilt"),
            "shots": picked(values, "shots", "shots_on_target", "goals", "xg"),
            "players": [{"name": n, **picked(v, *shown)} for n, v in players[name].items()],
        }

    match = {**SCOPE, "own": team(own, own_side), "opponent": team(opponent, other_side)}
    return {"matches": [match]}


PLAYERS = {"Moda Athletic": {"Serkan Acar": KEEPER}, "ITU Football": {"Emre Şahin": STRIKER}}


@every_tool
@pytest.mark.parametrize("own", ["ITU Football", "Moda Athletic"], ids=["away", "home"])
async def test_as02_the_backend_gives_the_same_output_as_the_sample_data(
    call: Call, own: str
) -> None:
    # IDs, names, units, order, the search for a player and the differences.
    teams = (own, "Moda Athletic") if own == "ITU Football" else (own, "ITU Football")
    sides = (AWAY, HOME) if own == "ITU Football" else (HOME, AWAY)
    coach = user(member("team-itu", own))

    output = await call(provider(Backend()), coach)

    expected = await call(FakeMetricsProvider(sample(*teams, *sides, PLAYERS)), coach)
    # As the model reads it: 90 and 90.0 are equal in Python, and not the same text.
    assert output.model_dump_json() == expected.model_dump_json()


async def test_as02_the_numbers_are_those_of_the_backend() -> None:
    # The other test compares two outputs. This one says what is in them.
    output = await TOOLS["compare_teams"](provider(Backend()), COACH)

    values = {(stat.id, stat.team): stat.value for stat in output.stats}
    assert values["ppda", "ITU Football"] == 13.4
    assert values["ppda", "Moda Athletic"] == 9.9
    assert values["ppda_diff", None] == 3.5  # not 3.5000000000000004
    assert values["xg_diff", None] == -0.86
    assert len(output.stats) == 24


async def test_as02_the_backend_is_asked_with_the_token_of_the_user() -> None:
    backend = Backend()

    await TOOLS["player_summary"](provider(backend), COACH)

    assert {request.headers["Authorization"] for request in backend.asked} == {f"Bearer {TOKEN}"}
    assert {request.method for request in backend.asked} == {"GET"}
    assert [str(request.url).removeprefix(BACKEND) for request in backend.asked] == [
        "/api/matches?season_id=s-2025",
        "/api/matches?season_id=s-2026",
        f"/api/matches/{MATCH}/metrics",
        f"/api/matches/{MATCH}",
    ]


async def test_as02_a_question_about_the_teams_does_not_need_the_line_up() -> None:
    backend = Backend()
    backend.instead[f"/api/matches/{MATCH}"] = httpx.Response(500)

    for name in ("team_metrics own", "shots opponent", "compare_teams"):
        assert (await TOOLS[name](provider(backend), COACH)).found

    assert f"/api/matches/{MATCH}" not in {request.url.path for request in backend.asked}


@pytest.mark.parametrize(
    ("in_the_match", "in_the_account"),
    [
        ("ITU FOOTBALL", "itu football"),
        ("KADIKÖY UNITED", "Kadıköy United"),
        ("İstanbul  Gençlik", "istanbul gençlik"),
    ],
)
async def test_as02_the_own_team_is_found_however_its_name_is_written(
    in_the_match: str, in_the_account: str
) -> None:
    coach = user(member("team-itu", in_the_account))
    away = Backend(home="Galata Rovers", away=in_the_match)
    home = Backend(home=in_the_match, away="Galata Rovers")

    for backend, values in ((away, AWAY), (home, HOME)):
        output = await TOOLS["team_metrics own"](provider(backend), coach)

        assert output.stats[0].value == values["possession"]
        # The name of the match page, on one line.
        assert {stat.team for stat in output.stats} == {" ".join(in_the_match.split())}


async def test_as02_the_team_with_exactly_the_name_of_the_account_is_the_own_one() -> None:
    backend = Backend(home="Şişli SK", away="Sisli SK")
    coach = user(member("team-itu", "SISLI SK"))

    output = await TOOLS["team_metrics own"](provider(backend), coach)

    assert {(stat.team, stat.id): stat.value for stat in output.stats}[
        "Sisli SK", "possession"
    ] == AWAY["possession"]


async def test_as02_a_match_that_the_team_did_not_play_has_no_own_side() -> None:
    scout = user(member("team-itu", "Kartal SK"))
    assert await provider(Backend()).check_access(MATCH, "team-itu", scout) is True

    for name in ("team_metrics own", "team_metrics opponent", "shots own", "compare_teams"):
        output = await TOOLS[name](provider(Backend()), scout)

        assert not output.found
        assert "did not play" in (output.reason or "")
        assert not re.search(r"\d", output.reason or "")
    # A player has a name, and it does not matter whose match it is.
    player = await TOOLS["player_summary"](provider(Backend()), scout)
    assert {(stat.player, stat.team) for stat in player.stats} == {("Emre Şahin", "ITU Football")}


async def test_as02_a_value_that_cannot_be_computed_is_left_out() -> None:
    backend = Backend()
    backend.metrics["teams"]["away"] |= {"xg": None, "ppda": None}
    backend.metrics["players"]["p-2"]["xg"] = None

    seen = {name: await call(provider(backend), COACH) for name, call in TOOLS.items()}

    ids = {name: [stat.id for stat in output.stats] for name, output in seen.items()}
    assert ids["team_metrics own"] == ["possession", "passing_accuracy", "field_tilt"]
    assert ids["shots own"] == ["shots", "shots_on_target", "goals"]
    assert "ppda" in ids["team_metrics opponent"]
    assert "xg" not in ids["player_summary"]
    # Nothing to compare it with.
    assert not {"xg", "xg_diff", "ppda", "ppda_diff"} & set(ids["compare_teams"])


async def test_as02_a_side_without_any_value_is_no_data_and_not_an_empty_list() -> None:
    backend = Backend()
    backend.metrics["teams"]["away"] = dict.fromkeys(AWAY)

    for name in ("team_metrics own", "shots own", "compare_teams"):
        output = await TOOLS[name](provider(backend), COACH)

        assert not output.found
        assert not re.search(r"\d", output.reason or "")


async def test_as02_a_match_without_events_is_no_data_and_not_a_list_of_zeros() -> None:
    # What the backend sends for it: a count of nothing is 0 there, and a share of nothing null.
    nothing = {**dict.fromkeys(AWAY, 0), "possession": None, "passing_accuracy": None}
    nothing |= {"ppda": None, "field_tilt": None}
    backend = Backend()
    backend.metrics["teams"] = {"home": nothing, "away": nothing}
    backend.metrics["players"]["p-2"] = {**dict.fromkeys(STRIKER, 0), "minutes": 90}

    for name, call in TOOLS.items():
        output = await call(provider(backend), COACH)

        assert not output.found, name
        assert not re.search(r"\d", output.reason or "")


async def test_as02_a_team_without_a_shot_has_zero_shots() -> None:
    backend = Backend()
    backend.metrics["teams"]["home"] |= {"shots": 0, "shots_on_target": 0, "goals": 0, "xg": 0}

    output = await TOOLS["shots opponent"](provider(backend), COACH)

    assert [stat.value for stat in output.stats] == [0, 0, 0, 0]


async def test_as02_a_long_name_or_a_line_break_in_it_does_not_stop_the_answer() -> None:
    # The backend takes names of 200 characters. The output of a tool takes 80, on one line.
    name = "ITU\nFootball\x9e " + "x" * 180
    coach = user(member("team-itu", name))
    backend = Backend(home="M" * 200, away=name)
    backend.players[1]["name"] = "Emre\x07\n" + "x" * 180

    (found, *_) = (
        await provider(backend).player_summary(PlayerSummaryInput(**SCOPE, player="emre"), coach)
    ).stats
    assert found.player is not None
    assert (found.player[:6], len(found.player)) == ("Emre x", 80)

    output = await TOOLS["compare_teams"](provider(backend), coach)

    assert output.found
    names = {stat.team for stat in output.stats if stat.team}
    assert {len(shown) for shown in names} == {80}
    assert any(shown.startswith("ITU Football x") for shown in names)


async def test_as02_an_opponent_without_a_name_does_not_stop_the_answer() -> None:
    output = await TOOLS["compare_teams"](provider(Backend(home=" ")), COACH)

    assert {stat.team for stat in output.stats if stat.team} == {"ITU Football", "Unknown"}


async def test_as11_only_a_match_in_a_season_of_the_team_may_be_read() -> None:
    # A member of two teams must not ask about the match of one with the quota of the other.
    backend = Backend()
    backend.seasons["s-other"] = [backend.listed("match-other")]
    both = user(member(), member("team-b", "Moda Athletic", "s-other"))
    asks = provider(backend)

    assert await asks.check_access(MATCH, "team-itu", both) is True
    assert await asks.check_access("match-old", "team-itu", both) is True
    assert await asks.check_access("match-other", "team-b", both) is True
    assert await asks.check_access("match-other", "team-itu", both) is False
    assert await asks.check_access(MATCH, "team-b", both) is False
    assert await asks.check_access("no-such-match", "team-itu", both) is False
    assert await asks.check_access(MATCH, "team-c", both) is False
    # What a user sends as a match is compared with the list, and never becomes a path.
    assert await asks.check_access("../auth/me", "team-itu", both) is False
    assert {request.url.path for request in backend.asked} == {"/api/matches"}


async def test_as11_a_member_of_two_teams_gets_the_side_of_the_team_that_asks() -> None:
    backend = Backend()
    backend.seasons["s-other"] = [backend.listed(MATCH)]
    both = user(member(), member("team-b", "Moda Athletic", "s-other"))
    asked = TeamMetricsInput(match_id=MATCH, team_id="team-b", team="own")

    output = await provider(backend).team_metrics(asked, both)

    assert (output.stats[0].team, output.stats[0].value) == ("Moda Athletic", HOME["possession"])


@pytest.mark.parametrize("path", [f"/api/matches/{MATCH}/metrics", f"/api/matches/{MATCH}"])
async def test_as11_a_match_that_was_deleted_a_moment_ago_is_not_available(path: str) -> None:
    backend = Backend()
    gone = {"code": "match_not_found", "message": "This match does not exist."}
    backend.instead[path] = httpx.Response(404, json=gone)

    output = await TOOLS["player_summary"](provider(backend), COACH)

    assert (output.found, output.reason) == (False, NOT_AVAILABLE)


@every_tool
async def test_as11_a_tool_reads_nothing_of_a_match_outside_of_the_library(call: Call) -> None:
    backend = Backend()
    backend.seasons["s-2026"] = []

    output = await call(provider(backend), COACH)

    assert not output.found
    assert {request.url.path for request in backend.asked} == {"/api/matches"}


async def test_as11_the_match_of_another_team_is_http_403_before_any_model_call() -> None:
    rig = make_assistant(provider=provider(Backend()))  # type: ignore[arg-type]
    both = user(member(), member("team-b", "Moda Athletic", "s-other"))

    with pytest.raises(Forbidden):
        await ask(rig, match_id=MATCH, team_id="team-b", ctx=both)

    assert rig.client.calls == []


FAILURES: dict[str, httpx.Response | Exception] = {
    "down": httpx.ConnectError("refused"),
    "slow": httpx.ReadTimeout("too slow"),
    "500": httpx.Response(500, json={"code": "internal_error", "message": "?"}),
    "500 with an empty list": httpx.Response(500, json=[]),  # not a season without matches
    "401": httpx.Response(401, json={"code": "invalid_token", "message": "?"}),
    "403": httpx.Response(403, json={"code": "forbidden", "message": "?"}),
    # The address of another service. A match that does not exist has a code of its own.
    "404": httpx.Response(404, json={"code": "not_found", "message": "?"}),
    "redirect": httpx.Response(302, headers={"Location": "http://elsewhere.test/"}),
    "no JSON": httpx.Response(200, text="<html>"),
    "other JSON": httpx.Response(200, json={"detail": "?"}),
}
every_failure = pytest.mark.parametrize("failure", FAILURES.values(), ids=FAILURES.keys())


@every_failure
@every_tool
async def test_as17_a_backend_that_fails_is_never_no_data(
    call: Call, failure: httpx.Response | Exception
) -> None:
    for path in ("/api/matches", f"/api/matches/{MATCH}/metrics"):
        backend = Backend()
        backend.instead[path] = failure

        with pytest.raises((httpx.HTTPError, ValueError)):
            await call(provider(backend), COACH)


@every_failure
async def test_as17_a_question_ends_with_http_503_and_the_log_repeats_no_token(
    failure: httpx.Response | Exception, caplog: pytest.LogCaptureFixture
) -> None:
    backend = Backend()
    backend.instead["/api/matches"] = failure
    rig = make_assistant(provider=provider(backend))  # type: ignore[arg-type]

    with caplog.at_level("DEBUG"), pytest.raises(MetricsUnavailable):
        await ask(rig, match_id=MATCH, team_id="team-itu", ctx=COACH)

    assert rig.client.calls == []
    assert "metrics provider failed in check_access" in caplog.text
    assert TOKEN not in caplog.text


@every_failure
async def test_as17_a_line_up_that_cannot_be_read_is_not_an_unknown_player(
    failure: httpx.Response | Exception,
) -> None:
    backend = Backend()
    backend.instead[f"/api/matches/{MATCH}"] = failure

    with pytest.raises((httpx.HTTPError, ValueError)):
        await TOOLS["player_summary unknown"](provider(backend), COACH)


def _without(values: dict[str, Any], name: str) -> dict[str, Any]:
    return {key: value for key, value in values.items() if key != name}


@pytest.mark.parametrize(
    "side",
    [{**AWAY, "ppda": "13.4"}, {**AWAY, "shots": True}, None],
    ids=["text", "true", "null"],
)
async def test_as17_other_metrics_than_agreed_are_a_failure(side: Any) -> None:
    backend = Backend()
    backend.metrics["teams"]["away"] = side

    with pytest.raises(ValidationError):
        await TOOLS["team_metrics own"](provider(backend), COACH)


async def test_as17_a_metric_with_another_name_does_not_look_like_one_without_data() -> None:
    shown = {**_TEAM_METRICS, **_SHOTS}
    for place, key, names in (("teams", "away", shown), ("players", "p-2", _PLAYER)):
        for name in names:
            backend = Backend()
            backend.metrics[place][key] = _without(backend.metrics[place][key], name)

            with pytest.raises(ValidationError, match=name):
                await TOOLS["player_summary"](provider(backend), COACH)


async def test_as17_a_player_without_metrics_is_a_failure() -> None:
    backend = Backend()
    del backend.metrics["players"]["p-2"]

    with pytest.raises(LookupError):
        await TOOLS["player_summary"](provider(backend), COACH)


DEVELOPMENT = Membership(team_id="team-itu", role="coach")  # of a development token


@pytest.mark.parametrize(
    "caller",
    [
        user(token=None),
        user(DEVELOPMENT, token=None),
        user(member("team-itu", None)),
        user(DEVELOPMENT.model_copy(update={"team_name": "ITU Football"})),
    ],
    ids=["no token", "development", "no name of the team", "no seasons"],
)
async def test_as17_an_identity_without_what_the_metrics_need_is_a_failure(
    caller: AuthContext,
) -> None:
    # It is seen before a model is paid, and is not "this match is not in your library".
    with pytest.raises(ValueError, match="backend"):
        await provider(Backend()).check_access(MATCH, "team-itu", caller)


async def test_as11_a_team_without_a_season_has_no_match() -> None:
    new = user(member().model_copy(update={"seasons": ()}))

    assert await provider(Backend()).check_access(MATCH, "team-itu", new) is False


def test_as02_the_setting_chooses_the_metrics_of_the_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    name = "tacticlens_ai.tools.backend:BackendMetricsProvider"
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("TACTICLENS_BACKEND_URL", BACKEND)
    for proxy in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(proxy, "http://proxy.test:3128")

    chosen = load_metrics_provider(name)

    assert isinstance(chosen, BackendMetricsProvider)
    assert str(chosen._client.base_url).rstrip("/") == BACKEND
    assert not any(chosen._client._mounts.values())  # the token does not pass a proxy
    assert chosen._client.timeout == httpx.Timeout(5.0)
    # Without an address the service does not start.
    monkeypatch.delenv("TACTICLENS_BACKEND_URL")
    with pytest.raises(ValueError, match="TACTICLENS_METRICS_PROVIDER") as error:
        load_metrics_provider(name)
    assert "TACTICLENS_BACKEND_URL" in str(error.value.__cause__)
