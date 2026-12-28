"""evals/run_real_tools.py: the assistant on the demo matches of the running backend (WBS-6.2).

The backend is played by a function that answers HTTP requests in the shape of its API; no file
of ``backend/`` is read. That the real one passes is shown by the run itself (ai-ci.yml).
"""

import asyncio
import json
import os
import signal
import sqlite3
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl

import httpx
import pytest

import gen_test_results
from evaluation import real_tools, run
from evaluation.checks import CATEGORIES
from evaluation.config import load_evaluation_config
from tacticlens_ai.auth import AuthContext
from tacticlens_ai.gateway import GatewayConfig, load_gateway_config
from tacticlens_ai.gateway.llm import ModelCall, RawResponse
from tacticlens_ai.tools import backend as tools
from tacticlens_ai.tools.schemas import ToolInput, ToolOutput

ROOT = Path(__file__).parents[2]
PASSWORD = "of-the-stand-in-1"  # noqa: S105
TOKEN = "header.claims.signature"  # noqa: S105


def team(possession: float, shots: int, xg: float | None) -> dict[str, Any]:
    values = {"possession": possession, "passes": 400, "passing_accuracy": possession + 25.5}
    values |= {"ppda": round(possession / 5, 1), "field_tilt": possession + 3.3, "shots": shots}
    return values | {"shots_on_target": shots // 2, "goals": 1, "xg": xg}


class Backend:
    """The demo team at home and away. Other values than the real demo data have."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.password = PASSWORD
        self.home = {"match-kadikoy": "ITU Football", "match-moda": "Moda Athletic"}
        self.away = {"match-kadikoy": "Kadıköy United", "match-moda": "ITU Football"}
        self.teams = {
            "match-kadikoy": {"home": team(61.7, 17, 2.13), "away": team(38.3, 8, 0.77)},
            "match-moda": {"home": team(52.9, 5, None), "away": team(47.1, 12, None)},
        }
        striker = {"minutes": 84, "passes": 47, "progressive_passes": 11, "shots": 3}
        self.striker = {**striker, "goals": 1, "xg": 0.41}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.asked.append(path)
        if path == "/api/auth/token":
            form = dict(parse_qsl(request.content.decode()))
            if form != {"username": "murat.kaya@itu.edu.tr", "password": self.password}:
                return httpx.Response(401, json={"code": "invalid_credentials", "message": "?"})
            return httpx.Response(200, json={"access_token": TOKEN, "token_type": "bearer"})
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        if path == "/api/auth/me":
            membership = {"team_id": "team-itu", "team_name": "ITU Football", "role": "coach"}
            membership["seasons"] = [{"season_id": "s-1"}]
            # Anybody can invite the demo coach into a team of their own.
            other = {"team_id": "t-9", "team_name": "Visitors", "role": "coach", "seasons": []}
            return httpx.Response(200, json={"user_id": "u-1", "memberships": [other, membership]})
        if path == "/api/matches":
            return httpx.Response(200, json=[self._match(name) for name in self.home])
        name = path.split("/")[3]
        if path.endswith("/metrics"):
            players = {"p-1": self.striker}
            return httpx.Response(200, json={"teams": self.teams[name], "players": players})
        lined_up = [{"player_id": "p-1", "name": "Arda Çelik", "side": "home"}]
        return httpx.Response(200, json={**self._match(name), "players": lined_up})

    def _match(self, name: str) -> dict[str, Any]:
        teams = {"home_team": self.home[name], "away_team": self.away[name]}
        return {"match_id": name, **teams}


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Backend:
    stand_in = Backend()
    monkeypatch.setattr(real_tools, "TRANSPORT", httpx.MockTransport(stand_in))
    monkeypatch.setattr(real_tools, "demo_password", lambda: PASSWORD)
    monkeypatch.setattr(run, "OUTPUT", tmp_path / "output")
    monkeypatch.setattr(run, "RECORDS", tmp_path / "runs")
    monkeypatch.setattr(run, "ENV_FILE", None)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    return stand_in


def test_the_assistant_tells_what_the_backend_says(
    backend: Backend, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assert real_tools.main([]) == run.PASSED
    shown = capsys.readouterr().out
    assert "PASSED" in shown
    assert "DRY RUN" in shown
    (report,) = (tmp_path / "output").glob("*/report.md")
    assert report.read_text("utf-8") in shown


def test_the_script_uses_every_tool_of_the_assistant(
    backend: Backend, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    used: set[str] = set()
    really = tools.BackendMetricsProvider._run

    async def noted(self: Any, tool: str, *arguments: Any) -> Any:
        used.add(tool)
        return await really(self, tool, *arguments)

    monkeypatch.setattr(tools.BackendMetricsProvider, "_run", noted)
    assert real_tools.main(["--repeat", "1"]) == run.PASSED
    assert used == {"team_metrics", "shots", "player_summary", "compare_teams"}


Change = Callable[[ToolInput, list[dict[str, Any]]], list[dict[str, Any]]]


def _value(
    tool: str, stat: str, change: Callable[[Any], Any], team: str = ""
) -> tuple[str, Change]:
    def changed(_: ToolInput, stats: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {**s, "value": change(s["value"])}
            if s["id"] == stat and team in (s["team"] or "")
            else s
            for s in stats
        ]

    return tool, changed


def _no_value_as_zero(_: ToolInput, stats: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if any(stat["id"] == "xg" for stat in stats):
        return stats
    return [*stats, {**stats[0], "id": "xg", "name": "xG", "value": 0}]


def _under_the_other_name(args: ToolInput, stats: list[dict[str, Any]]) -> list[dict[str, Any]]:
    names = {"ITU Football": "Kadıköy United", "Kadıköy United": "ITU Football"}
    return [{**stat, "team": names.get(stat["team"], stat["team"])} for stat in stats]


@pytest.mark.parametrize(
    ("tool", "change"),
    [
        _value("shots", "goals", lambda goals: goals + 1),
        _value("shots", "xg", lambda xg: xg + 0.01, team="Kadıköy"),
        _value("team_metrics", "field_tilt", lambda tilt: tilt - 0.1),
        _value("player_summary", "minutes", lambda _: 47),
        _value("compare_teams", "ppda", lambda ppda: ppda + 1, team="Kadıköy"),
        _value("compare_teams", "possession_diff", lambda difference: -difference),
        ("shots", _no_value_as_zero),
        ("team_metrics", _under_the_other_name),
        ("compare_teams", lambda _, stats: stats[:-1]),
    ],
)
def test_a_tool_that_differs_from_the_metrics_api_ends_the_run(
    backend: Backend,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tool: str,
    change: Change,
) -> None:
    # The number check of the assistant lets all of them through: every number has a source.
    really = getattr(tools.BackendMetricsProvider, tool)

    async def wrong(self: Any, args: ToolInput, ctx: AuthContext) -> ToolOutput:
        output = await really(self, args, ctx)
        if not output.found:
            return output
        stats = change(args, [stat.model_dump() for stat in output.stats])
        return type(output)(found=True, stats=stats)

    monkeypatch.setattr(tools.BackendMetricsProvider, tool, wrong)
    assert real_tools.main(["--repeat", "1"]) == run.NO_RESULT
    assert tool in capsys.readouterr().err


def test_a_tool_that_mixes_up_the_teams_ends_the_run(
    backend: Backend, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(tools, "_own_side", lambda match, name: "home")
    assert real_tools.main(["--repeat", "1"]) == run.NO_RESULT
    assert "match-moda" in capsys.readouterr().err  # the match that the team played away


def test_a_tool_that_does_not_look_which_team_is_asked_for_ends_the_run(
    backend: Backend, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    really = tools.BackendMetricsProvider.shots

    async def always_own(self: Any, args: Any, ctx: AuthContext) -> ToolOutput:
        return await really(self, args.model_copy(update={"team": "own"}), ctx)

    monkeypatch.setattr(tools.BackendMetricsProvider, "shots", always_own)
    assert real_tools.main(["--repeat", "1"]) == run.NO_RESULT
    assert "shots" in capsys.readouterr().err


def test_a_tool_that_finds_a_player_who_did_not_play_ends_the_run(
    backend: Backend, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    really = tools.BackendMetricsProvider.player_summary

    async def anybody(self: Any, args: Any, ctx: AuthContext) -> ToolOutput:
        return await really(self, args.model_copy(update={"player": "Arda Çelik"}), ctx)

    monkeypatch.setattr(tools.BackendMetricsProvider, "player_summary", anybody)
    assert real_tools.main(["--repeat", "1"]) == run.NO_RESULT
    assert "player_summary" in capsys.readouterr().err


def test_a_wrong_answer_is_noticed(backend: Backend) -> None:
    assert real_tools.main(["--repeat", "1", "--fault", "wrong-answer"]) == run.BELOW_THRESHOLD


def test_one_wrong_answer_of_the_script_is_enough(
    backend: Backend, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # With a model, five of six would be enough. A script makes no mistakes of its own.
    really = real_tools.Script._text

    def one_mistake(self: Any, case: Any, results: list[str]) -> str:
        about_xg = case.category == "accuracy" and case.expect["stats"][0]["id"] == "xg"
        return "Sorry." if about_xg else really(self, case, results)

    monkeypatch.setattr(real_tools.Script, "_text", one_mistake)
    assert real_tools.main(["--repeat", "1"]) == run.BELOW_THRESHOLD
    assert "real-04" in capsys.readouterr().out


def test_a_question_about_missing_data_needs_data_that_are_missing(
    backend: Backend, capsys: pytest.CaptureFixture[str]
) -> None:
    backend.teams["match-moda"]["away"]["xg"] = 1.2
    assert real_tools.main([]) == run.NO_RESULT
    assert "real-07" in capsys.readouterr().err


def test_demo_data_without_the_player_are_named(
    backend: Backend, capsys: pytest.CaptureFixture[str]
) -> None:
    backend.striker["progressive_passes"] = None
    assert real_tools.main([]) == run.NO_RESULT
    assert "real-06" in capsys.readouterr().err


def test_another_password_ends_the_run_and_is_not_shown(
    backend: Backend, capsys: pytest.CaptureFixture[str]
) -> None:
    backend.password = "changed-1"  # noqa: S105
    assert real_tools.main([]) == run.NO_RESULT
    printed = capsys.readouterr()
    assert "DEMO_PASSWORD" in printed.err
    assert PASSWORD not in printed.out + printed.err


def test_a_match_that_is_gone_is_named(
    backend: Backend, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def without_moda(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/api/matches/match-moda"):
            return httpx.Response(404, json={"code": "match_not_found", "message": "?"})
        return backend(request)

    monkeypatch.setattr(real_tools, "TRANSPORT", httpx.MockTransport(without_moda))
    assert real_tools.main([]) == run.NO_RESULT
    printed = capsys.readouterr().err
    assert "/api/matches/match-moda" in printed
    assert "404" in printed
    assert "docker compose up" not in printed  # it is running


def test_a_login_that_nobody_can_check_is_no_result(
    backend: Backend, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500) if request.url.path == "/api/auth/me" else backend(request)

    monkeypatch.setattr(real_tools, "TRANSPORT", httpx.MockTransport(broken))
    assert real_tools.main([]) == run.NO_RESULT
    assert "did not run" in capsys.readouterr().err


def test_a_backend_that_is_not_there_is_no_result(
    backend: Backend, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(real_tools, "TRANSPORT", httpx.MockTransport(refuse))
    assert real_tools.main([]) == run.NO_RESULT
    assert "docker compose up" in capsys.readouterr().err


@pytest.mark.parametrize(("code", "printed"), [(0, "\n"), (1, "")])
def test_without_demo_accounts_the_run_says_what_to_do(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], code: int, printed: str
) -> None:
    done = subprocess.CompletedProcess([], code, stdout=printed)
    monkeypatch.setattr(real_tools.subprocess, "run", lambda *_, **__: done)
    assert real_tools.main([]) == run.NO_RESULT
    assert "backend/.env" in capsys.readouterr().err


def test_the_password_is_the_one_of_the_running_container(monkeypatch: pytest.MonkeyPatch) -> None:
    commands = []

    def docker(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout=f"{PASSWORD}\n")

    monkeypatch.setattr(real_tools.subprocess, "run", docker)
    assert real_tools.demo_password() == PASSWORD
    assert commands == [["docker", "compose", "exec", "-T", "backend", "printenv", "DEMO_PASSWORD"]]


@pytest.mark.parametrize(
    "arguments",
    [
        ["--record"],
        ["--record", "--live", "--model", "cheap"],
        ["--record", "--live", "--model", "primary", "--repeat", "1"],
        ["--live", "--fault", "wrong-answer"],
    ],
)
def test_only_the_production_model_makes_evidence(backend: Backend, arguments: list[str]) -> None:
    assert real_tools.main(arguments) == run.NO_RESULT
    assert backend.asked == []


def test_a_run_costs_less_than_its_cap() -> None:
    config = load_evaluation_config(run.CONFIG)
    models = load_gateway_config(ROOT / "config/models.toml").models
    for alias, cap in config.cap_usd.items():
        asked = len(real_tools.QUESTIONS) * config.repeats
        assert run.estimate_micro_usd(models[alias], asked, config) <= cap * 1_000_000, alias


def test_the_local_model_is_asked_where_the_settings_say(
    backend: Backend, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked_at: list[str | None] = []

    def client(config: GatewayConfig, **_: object) -> real_tools.Script:
        asked_at.append(config.models["local"].api_base)
        raise run.CannotRun("far enough for this test")

    monkeypatch.setattr("tacticlens_ai.gateway.client.LiteLLMClient", client)
    monkeypatch.setenv("TACTICLENS_USAGE_DB", str(tmp_path / "usage.sqlite3"))
    monkeypatch.setenv("TACTICLENS_OLLAMA_URL", "http://ollama:11434")
    assert real_tools.main(["--live", "--model", "local", "--repeat", "1"]) == run.NO_RESULT
    assert asked_at == ["http://ollama:11434"]


def test_a_live_run_becomes_a_record_that_the_test_report_reads(
    backend: Backend, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # In place of the paid model. Everything else is as in a live run.
    monkeypatch.setattr(real_tools, "_client", lambda options, cases, *_: real_tools.Script(cases))
    monkeypatch.setenv("TACTICLENS_USAGE_DB", str(tmp_path / "usage.sqlite3"))

    web = "http://localhost:28180"
    arguments = ["--live", "--model", "primary", "--record", "--url", web]
    assert real_tools.main(arguments) == run.PASSED

    # The reserved team of the evaluation has a monthly budget of its own (contracts, section 2).
    with sqlite3.connect(tmp_path / "usage.sqlite3") as usage:
        assert usage.execute("select distinct team_id, user_id from usage").fetchall() == [
            ("evaluation", "evaluation")
        ]
        assert usage.execute("select team_id from quota").fetchall() == [("evaluation",)]
    catalog = gen_test_results.load_catalog(ROOT / "tests/scenarios.toml")
    (record,) = gen_test_results.load_records(tmp_path / "runs", ROOT, catalog.scenarios)
    assert record.name == "evaluation-backend"
    assert record.changed_inputs == ()
    assert {status for status, _ in record.scenarios.values()} == {"PASS"}
    inputs = json.loads((tmp_path / "runs/evaluation-backend.json").read_text("utf-8"))["inputs"]
    assert {"src/tacticlens_ai/tools/backend.py", "src/tacticlens_ai/auth/backend.py"} <= set(
        inputs
    )
    assert "evals/evaluation/real_tools.py" in inputs
    # The sample data have no part in it, and a file of the backend is not ours.
    assert not [name for name in inputs if "fixtures" in name or name.startswith("backend/")]
    assert PASSWORD not in json.dumps(inputs)
    command = json.loads((tmp_path / "runs/evaluation-backend.json").read_text("utf-8"))["command"]
    assert command.endswith(f"--live --url {web}")


def test_a_fault_is_a_part_of_the_command(backend: Backend, tmp_path: Path) -> None:
    real_tools.main(["--repeat", "1", "--fault", "wrong-answer"])
    (details,) = (tmp_path / "output").glob("*/run.json")
    assert json.loads(details.read_text("utf-8"))["command"].endswith("--fault wrong-answer")


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP])
def test_a_paid_run_that_is_stopped_says_what_it_has_spent(
    backend: Backend,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    number: int,
) -> None:
    class Stopped(real_tools.Script):
        calls = 0

        async def complete(self, call: ModelCall) -> RawResponse:
            self.calls += 1
            if self.calls == 12:
                os.kill(os.getpid(), number)
                await asyncio.sleep(30)
            return await super().complete(call)

    monkeypatch.setattr(real_tools, "_client", lambda options, cases, *_: Stopped(cases))
    monkeypatch.setenv("TACTICLENS_USAGE_DB", str(tmp_path / "usage.sqlite3"))
    # Without this a run that does not listen would end the tests as well.
    before = signal.signal(number, lambda *_: None)
    try:
        assert real_tools.main(["--live", "--repeat", "1"]) == run.NO_RESULT
    finally:
        signal.signal(number, before)
    assert "stopped" in capsys.readouterr().err
    (details,) = (tmp_path / "output").glob("*/run.json")
    assert json.loads(details.read_text("utf-8"))["spent_micro_usd"] > 0
    # What the open questions held of the monthly budget is given back at once.
    with sqlite3.connect(tmp_path / "usage.sqlite3") as usage:
        assert usage.execute("select count(*) from reservation").fetchone() == (0,)


def test_a_question_that_breaks_does_not_take_the_other_answers_with_it(
    backend: Backend, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    really = real_tools.Host.answer

    async def breaks(self: Any, question_id: str) -> dict[str, Any]:
        if question_id == "real-03":
            raise sqlite3.OperationalError("the disk is full")
        return await really(self, question_id)

    monkeypatch.setattr(real_tools.Host, "answer", breaks)
    assert real_tools.main(["--repeat", "1"]) == run.NO_RESULT
    (answers,) = (tmp_path / "output").glob("*/answers.json")
    kept = {answer["id"]: answer for answer in json.loads(answers.read_text("utf-8"))}
    assert len(kept) == 10
    assert kept["real-03"]["error"] == "the evaluation failed: OperationalError"
    assert kept["real-04"]["status"] == "answered"


def test_the_questions_cover_the_categories_in_both_languages() -> None:
    ids = [question.id for question in real_tools.QUESTIONS]
    assert len(set(ids)) == len(ids)
    assert {question.category for question in real_tools.QUESTIONS} == set(CATEGORIES)
    assert {question.language for question in real_tools.QUESTIONS} == {"en", "tr"}
