"""A whole evaluation run (evals/run_eval.py), without a real model.

The tests that end in ``_through_promptfoo`` start the real promptfoo with the scripted
stand-in model; they are skipped where promptfoo is not installed (evals/README.md).
"""

import asyncio
import json
import os
import re
import signal
from pathlib import Path
from typing import Any

import pytest
import yaml
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import gen_test_results
from evaluation import promptfoo_hooks, run
from evaluation.config import load_evaluation_config
from evaluation.dataset import load_questions, team_names
from evaluation.gate import Attempt
from evaluation.host import Host, build_host
from evaluation.library import TEAM
from evaluation.run import Options, main, promptfoo_command, subprocess_environment
from evaluation.stand_in import StandInModel
from support.langfuse_stand_in import SECRET, PromptServer, tracing, without_network
from tacticlens_ai.assistant.config import load_assistant_config
from tacticlens_ai.gateway import load_gateway_config
from tacticlens_ai.observability.prompts import publish_prompt
from tacticlens_ai.observability.tracing import LangfuseTracing
from tacticlens_ai.usage import SqliteUsageStore

ROOT = Path(__file__).parents[2]
QUESTIONS = {s: load_questions(ROOT / f"evals/datasets/{s}.yaml") for s in ("dev", "test")}
KEY = "sk-ant-test-0123456789abcdef"

needs_promptfoo = pytest.mark.skipif(
    promptfoo_command() is None, reason="promptfoo is not installed (evals/README.md)"
)


@pytest.fixture(autouse=True)
def output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Nothing is written into the project, and no .env of the machine is read."""
    monkeypatch.setattr(run, "OUTPUT", tmp_path / "output")
    monkeypatch.setattr(run, "RECORDS", tmp_path / "runs")
    monkeypatch.setattr(run, "ENV_FILE", None)
    monkeypatch.setenv("TACTICLENS_USAGE_DB", str(tmp_path / "usage.sqlite3"))
    return tmp_path / "output"


# --- the stand-in model -----------------------------------------------------------------


async def stand_in_host(
    split: str, fault: str | None = None, model: str = "cheap", cap: int = 10**7
) -> Host:
    questions = QUESTIONS[split]

    async def no_wait(_: float) -> None: ...

    return await build_host(
        client=StandInModel(questions, fault=fault),
        store=SqliteUsageStore(":memory:"),
        gateway_config=load_gateway_config(ROOT / "config/models.toml"),
        assistant_config=load_assistant_config(ROOT / "config/assistant.toml"),
        questions=questions,
        model=model,
        cap_micro_usd=cap,
        monthly_micro_usd=10**8,
        sleep=no_wait,
    )


async def stand_in_attempts(split: str, fault: str | None = None) -> list[Attempt]:
    host = await stand_in_host(split, fault)
    made = []
    for question in QUESTIONS[split]:
        reply = await host.answer(question.id)
        made.append(Attempt(question.id, 0, reply.get("output"), reply.get("error")))
    return made


@pytest.mark.parametrize("split", ["dev", "test"])
async def test_the_stand_in_answers_every_question_right(split: str) -> None:
    summary = run.grade_run(QUESTIONS[split], await stand_in_attempts(split), repeats=1)
    assert summary.failures == []
    assert summary.passed


@pytest.mark.parametrize("split", ["dev", "test"])
async def test_ev06_wrong_answers_get_past_the_assistant_and_not_past_the_gate(split: str) -> None:
    attempts = await stand_in_attempts(split, fault="wrong-answer")
    # The numbers have a source, so the assistant's own check lets the answers through.
    assert all(attempt.given["status"] != "rejected" for attempt in attempts if attempt.given)
    summary = run.grade_run(QUESTIONS[split], attempts, repeats=1)
    assert summary.measure("EV-01").passed == 0
    assert summary.measure("EV-05").ok
    assert summary.complete
    assert not summary.passed


async def test_ev10_an_unreachable_provider_gives_no_result_for_any_question() -> None:
    attempts = await stand_in_attempts("dev", fault="unreachable")
    assert all(attempt.given is None for attempt in attempts)
    summary = run.grade_run(QUESTIONS["dev"], attempts, repeats=1)
    assert not summary.complete
    assert "connection" in summary.problems[0]


@pytest.mark.parametrize("split", ["dev", "test"])
@pytest.mark.parametrize("model", ["primary", "cheap"])
async def test_ev07_a_run_that_costs_what_is_expected_fits_under_its_cap(
    model: str, split: str
) -> None:
    # The cap has to leave room for the most that the last call could cost, or a normal
    # run ends incomplete although it is far from the cap.
    config = load_evaluation_config(ROOT / "config/evaluation.toml")
    host = await stand_in_host(split, model=model, cap=int(config.cap_usd[model] * 1_000_000))
    for question in QUESTIONS[split] * config.repeats:
        assert "output" in await host.answer(question.id)
    models = load_gateway_config(ROOT / "config/models.toml").models
    estimate = run.estimate_micro_usd(models[model], 30, config)
    assert estimate <= host.client.spent_micro_usd * 1.01  # the stand-in uses what is expected


# --- before the start -------------------------------------------------------------------


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Notes every attempt to start promptfoo, and starts nothing."""
    attempts: list[Any] = []

    async def note(*args: Any, **kwargs: Any) -> None:
        attempts.append(args)
        raise AssertionError("promptfoo was started")

    monkeypatch.setattr(run, "start_promptfoo", note)
    # So that these tests do not need promptfoo, which is never started here.
    monkeypatch.setattr(run, "promptfoo_command", lambda: ["promptfoo"])
    return attempts


def test_ev11_live_without_a_key_stops_before_the_first_question(
    started: list[Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--split", "dev", "--model", "cheap", "--live"]) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err
    assert started == []


@pytest.mark.parametrize("extra", [["--fault", "wrong-answer"], ["--fault", "unreachable"]])
def test_ev11_a_fault_cannot_be_combined_with_live(
    started: list[Any], extra: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    assert main(["--split", "dev", "--live", *extra]) == 2
    assert started == []


@pytest.mark.parametrize(
    "arguments",
    [
        ["--record"],
        ["--record", "--live", "--model", "cheap"],
        ["--record", "--live", "--model", "primary", "--repeat", "1"],
    ],
)
def test_ev11_only_a_whole_live_run_of_the_production_model_is_evidence(
    started: list[Any],
    arguments: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    assert main(["--split", "dev", *arguments]) == 2
    assert "--record" in capsys.readouterr().err
    assert started == []


@pytest.mark.parametrize("name", ["TACTICLENS_GATEWAY_CONFIG", "TACTICLENS_ASSISTANT_CONFIG"])
def test_ev11_a_run_with_other_settings_than_the_committed_ones_is_no_evidence(
    started: list[Any],
    name: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Also when the other file is named in .env and not in the environment.
    file = "models.toml" if "GATEWAY" in name else "assistant.toml"
    (tmp_path / ".env").write_text(f"{name}={ROOT / 'config' / file}\n", "utf-8")
    monkeypatch.setattr(run, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    assert main(["--split", "dev", "--model", "primary", "--live", "--record"]) == 2
    assert name in capsys.readouterr().err
    assert started == []


def test_ev07_a_run_whose_estimate_is_above_its_cap_is_not_started(
    started: list[Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    arguments = ["--split", "dev", "--model", "primary", "--live", "--max-cost-usd", "0.40"]
    assert main(arguments) == 2
    message = capsys.readouterr().err
    assert "0.462" in message  # 30 x (5700 x 2 + 400 x 10) micro-USD
    assert "0.40" in message
    assert started == []


def test_ev07_the_cap_of_the_configuration_cannot_be_raised(
    started: list[Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--split", "dev", "--model", "cheap", "--max-cost-usd", "0.05"]) == 2
    assert "0.04" in capsys.readouterr().err
    assert started == []


@pytest.mark.parametrize("cap", ["0,02", "nan", "inf", "-1", ""])
def test_ev07_a_cap_that_is_no_amount_is_a_mistake_and_not_a_failed_evaluation(
    started: list[Any], cap: str
) -> None:
    # Python itself ends with 1 when a program breaks, so 1 never stands for a result.
    with pytest.raises(SystemExit) as ended:
        main(["--split", "dev", f"--max-cost-usd={cap}"])
    assert ended.value.code == 2
    assert started == []


def test_the_default_run_is_free(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Options] = []

    async def note(options: Options) -> int:
        seen.append(options)
        return 0

    monkeypatch.setattr(run, "run", note)
    assert main(["--split", "dev"]) == 0
    assert (seen[0].live, seen[0].record, seen[0].fault) == (False, False, None)


def test_ev11_promptfoo_gets_no_key_and_no_other_secret(tmp_path: Path) -> None:
    parent = {
        "PATH": "/usr/bin",
        "LANG": "C.UTF-8",
        "ANTHROPIC_API_KEY": KEY,
        "DEV_AUTH_TOKENS": "{}",
        "OPENAI_API_KEY": "x",
        "GITHUB_TOKEN": "x",
        "PROMPTFOO_API_KEY": "x",
    }
    passed_on = subprocess_environment(parent, tmp_path)
    assert KEY not in passed_on.values()
    assert not [name for name in passed_on if re.search("KEY|TOKEN", name)]
    assert passed_on["PATH"].endswith("/usr/bin")
    assert passed_on["PROMPTFOO_DISABLE_TELEMETRY"] == "1"


# --- promptfoo's side -------------------------------------------------------------------


def test_the_checks_in_promptfoo_are_the_checks_of_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    question = QUESTIONS["dev"][0]
    path = tmp_path / "cases.json"
    run.write_cases([question.case(team_names()[question.match_id], "prompt")], path)
    monkeypatch.setenv(promptfoo_hooks.CASES, str(path))
    stats = [
        {"id": "possession", "value": 54.3, "team": "Kartal SK", "player": None},
        {"id": "possession", "value": 45.7, "team": "Yıldız FK", "player": None},
    ]
    output = {
        "answer": "Your possession was 54.3 and theirs 45.7.",
        "status": "answered",
        "used_stats": stats,
        "tool_results": [json.dumps({"stats": stats})],
    }
    context = {"vars": {"id": "dev-01"}}
    assert promptfoo_hooks.correct(output, context)["pass"] is True
    assert promptfoo_hooks.grounded(output, context)["pass"] is True
    output["answer"] = "Your possession was 45.7 and theirs 54.4."
    assert promptfoo_hooks.correct(output, context)["pass"] is False
    assert promptfoo_hooks.grounded(output, context) == {
        "pass": False,
        "score": 0.0,
        "reason": "no source in the tool results: 54.4",
    }


def test_the_two_configurations_of_promptfoo_differ_only_in_their_question_set() -> None:
    dev, test = (
        (ROOT / f"evals/promptfooconfig.{split}.yaml").read_text("utf-8")
        for split in ("dev", "test")
    )
    assert dev.replace("dev", "test") == test
    config = yaml.safe_load(dev)
    assert config["tests"] == "file://datasets/dev.yaml"
    assert {check["metric"] for check in config["defaultTest"]["assert"]} == {"grounded", "correct"}


# --- the whole chain, without promptfoo ---------------------------------------------------


@pytest.fixture
def short_cut(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """In place of promptfoo: asks every question over the socket and notes the answers."""
    folders: list[Path] = []

    async def ask(options: Options, _: Any, folder: Path, directory: Path) -> None:
        folders.append(folder)
        monkeypatch.setenv(promptfoo_hooks.SOCKET, str(folder / "host.sock"))
        results = []
        for question in QUESTIONS[options.split]:
            for n in range(options.repeats):
                values = {"vars": {"id": question.id}}
                reply = await asyncio.to_thread(promptfoo_hooks.call_api, "", {}, values)
                results.append({**values, "repeatIndex": n, "response": reply})
        text = json.dumps({"results": {"results": results}})
        (directory / "results.json").write_text(text, "utf-8")

    monkeypatch.setattr(run, "start_promptfoo", ask)
    monkeypatch.setattr(run, "promptfoo_command", lambda: ["promptfoo"])
    return folders


@pytest.fixture
def real_client(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The client of the real provider, replaced by the stand-in; notes the keys it gets."""
    keys: list[str] = []

    def build(_: Any, anthropic_api_key: Any) -> StandInModel:
        keys.append(anthropic_api_key.get_secret_value())
        return StandInModel([*QUESTIONS["dev"], *QUESTIONS["test"]])

    monkeypatch.setattr("tacticlens_ai.gateway.client.LiteLLMClient", build)
    return keys


def test_ev11_without_live_the_key_is_not_used_and_the_usage_database_not_touched(
    short_cut: list[Path], real_client: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    assert main(["--split", "dev"]) == 0
    assert short_cut
    assert real_client == []
    assert not (tmp_path / "usage.sqlite3").exists()


def test_ev07_a_live_run_is_written_to_the_usage_database_with_its_monthly_budget(
    short_cut: list[Path], real_client: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    assert main(["--split", "dev", "--live", "--repeat", "1"]) == 0
    assert real_client == [KEY]

    async def saved() -> tuple[set[tuple[str, str]], int | None]:
        store = SqliteUsageStore(tmp_path / "usage.sqlite3")
        rows = await store.list_records()
        return {(row.team_id, row.purpose) for row in rows}, await store.get_quota(TEAM)

    rows, quota = asyncio.run(saved())
    assert rows == {("evaluation", "evaluation")}
    config = load_evaluation_config(ROOT / "config/evaluation.toml")
    assert quota == int(config.monthly_budget_usd * 1_000_000)


def test_the_local_model_is_asked_where_the_settings_say(
    short_cut: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TACTICLENS_OLLAMA_URL", "http://ollama:11434")
    arguments = run._parser().parse_args(["--split", "dev", "--model", "local", "--live"])
    setup = run._set_up(run._options(arguments))
    assert setup.gateway_config.models["local"].api_base == "http://ollama:11434"


@pytest.mark.parametrize("live", [True, False])
def test_only_a_live_run_is_traced(
    live: bool, short_cut: list[Path], real_client: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    exporter = InMemorySpanExporter()
    monkeypatch.setattr("langfuse.Langfuse", without_network(exporter))
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", f"pk-lf-test-evaluation-{live}")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", SECRET)

    assert main(["--split", "dev", "--repeat", "1", *(["--live"] if live else [])]) == 0

    # The scripted answers of a dry run say nothing about the assistant.
    questions = [s for s in exporter.get_finished_spans() if s.name == "assistant-question"]
    assert len(questions) == (len(QUESTIONS["dev"]) if live else 0)
    assert all(s.attributes["langfuse.trace.tags"] == ("evaluation",) for s in questions)


def test_ob09_a_live_run_is_linked_to_the_prompt_in_langfuse(
    short_cut: list[Path], real_client: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    exporter, prompts = InMemorySpanExporter(), PromptServer()
    monkeypatch.setattr("langfuse.Langfuse", without_network(exporter, prompts))
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test-evaluation-linked")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", SECRET)
    config = load_assistant_config(ROOT / "config/assistant.toml")
    with tracing(prompts=prompts) as traces:
        publish_prompt(traces.client, config.prompt, config.system_prompt)

    assert main(["--split", "dev", "--repeat", "1", "--live"]) == 0

    calls = [s for s in exporter.get_finished_spans() if s.name == "model-call"]
    assert calls
    assert {s.attributes.get("langfuse.observation.prompt.version") for s in calls} == {1}


def test_ev10_the_result_of_a_live_run_is_written_before_the_traces_are_sent(
    short_cut: list[Path], real_client: list[str], output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Langfuse may take its time, and somebody may press Ctrl-C: the answers are paid for.
    monkeypatch.setattr("langfuse.Langfuse", without_network())
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test-evaluation-written")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", SECRET)
    written: list[list[Path]] = []
    close = LangfuseTracing.close

    def note(self: LangfuseTracing) -> None:
        written.append(list(output.glob("*/run.json")))
        close(self)

    monkeypatch.setattr(LangfuseTracing, "close", note)

    assert main(["--split", "dev", "--repeat", "1", "--live"]) == 0

    assert [len(files) for files in written] == [1]


@pytest.mark.parametrize("name", ["SIGTERM", "SIGHUP"])
def test_ev10_a_run_that_is_stopped_is_incomplete_and_leaves_no_open_socket(
    output: Path, name: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folders: list[Path] = []

    async def stopped(_: Options, __: Any, folder: Path, ___: Path) -> None:
        folders.append(folder)
        os.kill(os.getpid(), getattr(signal, name))
        await asyncio.sleep(10)

    monkeypatch.setattr(run, "start_promptfoo", stopped)
    monkeypatch.setattr(run, "promptfoo_command", lambda: ["promptfoo"])
    assert main(["--split", "dev"]) == 2
    assert "stopped" in capsys.readouterr().err
    assert not folders[0].exists()
    assert "spent_micro_usd" in json.loads((only_run(output) / "run.json").read_text("utf-8"))


def test_a_folder_that_cannot_hold_the_socket_is_a_reason_and_not_a_failed_evaluation(
    short_cut: list[Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    long = tmp_path / ("x" * 120)  # a socket has a path of about 100 characters at most
    long.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(long))
    assert main(["--split", "dev"]) == 2
    assert "did not run" in capsys.readouterr().err


def test_a_run_with_a_fault_says_so_wherever_its_result_is_kept(
    short_cut: list[Path], output: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--split", "test", "--repeat", "1", "--fault", "wrong-answer"]) == 3
    directory = only_run(output)
    assert "--fault wrong-answer" in capsys.readouterr().out
    assert "--fault wrong-answer" in (directory / "report.md").read_text("utf-8")
    details = json.loads((directory / "run.json").read_text("utf-8"))
    assert details["fault"] == "wrong-answer"
    assert details["command"].endswith("--fault wrong-answer")


@pytest.mark.parametrize(
    ("times", "text"),
    [
        ([4000], "half within 4.0 s, 90% within 4.0 s, slowest 4.0 s"),
        (
            [n * 1000 for n in range(10, 0, -1)],
            "half within 5.0 s, 90% within 9.0 s, slowest 10.0 s",
        ),
    ],
)
def test_the_answer_times_are_summed_up(times: list[int], text: str) -> None:
    attempts = [Attempt("a", n, {"latency_ms": time}, None) for n, time in enumerate(times)]
    assert run._answer_times([*attempts, Attempt("a", 99, None, "failed")]) == text


# --- the whole chain --------------------------------------------------------------------


def only_run(output: Path) -> Path:
    (directory,) = output.iterdir()
    return directory


@needs_promptfoo
def test_a_dry_run_passes_and_says_what_it_is_through_promptfoo(
    output: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--split", "dev", "--model", "cheap", "--repeat", "2"]) == 0
    printed = capsys.readouterr().out
    assert "DRY RUN" in printed
    directory = only_run(output)
    report = (directory / "report.md").read_text("utf-8")
    assert "DRY RUN" in report
    saved = json.loads((directory / "run.json").read_text("utf-8"))
    assert saved["live"] is False
    results = json.loads((directory / "results.json").read_text("utf-8"))["results"]["results"]
    assert len(results) == 20
    # promptfoo's own verdict and the gate agree on every single answer.
    assert all(result["success"] for result in results)
    for file in directory.iterdir():
        assert KEY not in file.read_text("utf-8")


@needs_promptfoo
def test_ev06_wrong_answers_fail_the_build_through_promptfoo(
    output: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    arguments = ["--split", "test", "--model", "cheap", "--repeat", "1", "--fault", "wrong-answer"]
    assert main(arguments) == 3
    printed = capsys.readouterr().out
    assert "FAILED" in printed
    assert "--fault wrong-answer" in printed  # it looks like a real failure otherwise
    results = json.loads((only_run(output) / "results.json").read_text("utf-8"))
    failed = {r["vars"]["id"] for r in results["results"]["results"] if not r["success"]}
    assert failed >= {f"test-0{n}" for n in range(1, 6)}


@needs_promptfoo
def test_ev07_a_run_that_reaches_its_cap_is_incomplete_through_promptfoo(
    output: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run, "estimate_micro_usd", lambda *_: 0)
    arguments = ["--split", "dev", "--model", "cheap", "--repeat", "1", "--max-cost-usd", "0.006"]
    assert main(arguments) == 2
    assert "cost cap" in capsys.readouterr().out
    saved = json.loads((only_run(output) / "run.json").read_text("utf-8"))
    assert 0 < saved["spent_micro_usd"] <= 6000


# --- recording and grading again ----------------------------------------------------------


def finished_run(
    output: Path,
    *,
    live: bool,
    model: str = "primary",
    split: str = "dev",
    fault: str | None = None,
    **changes: Any,
) -> Path:
    """The files of a run, written without promptfoo."""
    attempts = asyncio.run(stand_in_attempts(split, fault))
    directory = output / "a-run"
    directory.mkdir(parents=True)
    results = [
        {"vars": {"id": a.question_id}, "repeatIndex": n, "response": {"output": a.given}}
        for a in attempts
        for n in range(3)
    ]
    (directory / "results.json").write_text(json.dumps({"results": {"results": results}}), "utf-8")
    details = {
        "split": split,
        "model": model,
        "provider_model": "claude-sonnet-5-6",
        "repeats": 3,
        "live": live,
        "started_at": "2026-12-23T20:00:00+03:00",
        "commit": "abc1234",
        "command": f"uv run python evals/run_eval.py --split {split} --model {model} --live",
        "spent_micro_usd": 400_000,
        "cap_micro_usd": 500_000,
        "asked_with": run.digests(run.ASKED_WITH),
        "other_settings": [],
        **changes,
    }
    (directory / "run.json").write_text(json.dumps(details), "utf-8")
    return directory


def test_a_finished_run_is_graded_again_without_asking_a_model(
    output: Path, started: list[Any], capsys: pytest.CaptureFixture[str]
) -> None:
    directory = finished_run(output, live=True)
    assert main(["--regrade", str(directory)]) == 0
    assert "PASSED" in capsys.readouterr().out
    assert started == []
    results = directory / "results.json"
    text = results.read_text("utf-8")
    assert "Your possession was 54.3" in text
    results.write_text(text.replace("Your possession was 54.3", "It was 54.4"), "utf-8")
    assert main(["--regrade", str(directory)]) == 3


def test_a_live_run_becomes_a_record_that_the_test_report_reads(
    output: Path, tmp_path: Path
) -> None:
    assert main(["--regrade", str(finished_run(output, live=True)), "--record"]) == 0
    record = tmp_path / "runs/evaluation-dev.json"
    data = json.loads(record.read_text("utf-8"))
    assert data["scenarios"]["EV-01"]["status"] == "PASS"
    assert "15 of 15" in data["scenarios"]["EV-01"]["actual"]
    assert set(data["scenarios"]) == {f"EV-0{n}" for n in (1, 2, 3, 4, 5, 8, 9)}
    assert "config/prompts/assistant_system.md" in data["inputs"]
    assert "evals/evaluation/checks.py" in data["inputs"]
    catalog = gen_test_results.load_catalog(ROOT / "tests/scenarios.toml")
    (read,) = gen_test_results.load_records(record.parent, ROOT, catalog.scenarios)
    assert read.changed_inputs == ()


@pytest.mark.parametrize(
    "changes",
    [
        {"live": False},
        {"live": True, "model": "cheap"},
        {"live": True, "repeats": 1},
        {"live": True, "other_settings": ["TACTICLENS_ASSISTANT_CONFIG"]},
    ],
)
def test_ev11_a_run_that_is_no_evidence_never_becomes_a_record(
    output: Path, tmp_path: Path, changes: dict[str, Any]
) -> None:
    assert main(["--regrade", str(finished_run(output, **changes)), "--record"]) == 2
    assert not (tmp_path / "runs").exists()


def test_a_run_below_a_threshold_is_recorded_as_failed(output: Path, tmp_path: Path) -> None:
    directory = finished_run(output, live=True, fault="wrong-answer")
    assert main(["--regrade", str(directory), "--record"]) == 3
    data = json.loads((tmp_path / "runs/evaluation-dev.json").read_text("utf-8"))
    status = {name: scenario["status"] for name, scenario in data["scenarios"].items()}
    assert (status["EV-01"], status["EV-05"], status["EV-08"]) == ("FAIL", "PASS", "FAIL")
    assert "0 of 15" in data["scenarios"]["EV-01"]["actual"]


def test_a_record_names_the_files_as_they_were_when_the_model_was_asked(
    output: Path, tmp_path: Path
) -> None:
    prompt = "config/prompts/assistant_system.md"
    asked_with = {**run.digests(run.ASKED_WITH), prompt: "0" * 64}
    directory = finished_run(output, live=True, asked_with=asked_with)
    assert main(["--regrade", str(directory), "--record"]) == 0
    data = json.loads((tmp_path / "runs/evaluation-dev.json").read_text("utf-8"))
    assert data["inputs"][prompt] == "0" * 64


def test_a_record_depends_on_everything_that_decides_what_is_asked_and_how_it_is_graded() -> None:
    source = "src/tacticlens_ai"
    assert set(run.ASKED_WITH) >= {
        "config/assistant.toml",
        "config/models.toml",
        "config/prompts/assistant_system.md",
        "evals/evaluation/host.py",
        "evals/evaluation/library.py",
        f"{source}/assistant/grounding.py",
        f"{source}/assistant/service.py",
        f"{source}/gateway/client.py",
        f"{source}/gateway/gateway.py",
        f"{source}/gateway/llm.py",
        f"{source}/tools/base.py",
        f"{source}/tools/fake.py",
        f"{source}/tools/fixtures/matches.json",
        f"{source}/tools/registry.py",
        f"{source}/tools/schemas.py",  # the descriptions of the parameters are prompt text
    }
    assert set(run.GRADED_WITH) >= {
        "config/evaluation.toml",
        "evals/evaluation/checks.py",
        "evals/evaluation/dataset.py",
        "evals/evaluation/gate.py",
    }
    # The assistant reads its prompt from the file that is listed.
    text = (ROOT / "config/prompts/assistant_system.md").read_text("utf-8").strip()
    assert load_assistant_config(ROOT / "config/assistant.toml").system_prompt.strip() == text


def test_ev10_an_incomplete_run_is_recorded_as_not_run(output: Path, tmp_path: Path) -> None:
    directory = finished_run(output, live=True)
    results = json.loads((directory / "results.json").read_text("utf-8"))
    del results["results"]["results"][0]
    (directory / "results.json").write_text(json.dumps(results), "utf-8")
    assert main(["--regrade", str(directory), "--record"]) == 2
    data = json.loads((tmp_path / "runs/evaluation-dev.json").read_text("utf-8"))
    assert {scenario["status"] for scenario in data["scenarios"].values()} == {"NOT RUN"}
    assert "dev-01" in data["scenarios"]["EV-01"]["actual"]


def test_the_report_of_a_github_job_is_shown_on_its_page(
    output: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(page))
    main(["--regrade", str(finished_run(output, live=True))])
    assert "| EV-01 |" in page.read_text("utf-8")


def test_run_eval_is_the_command_of_the_runner() -> None:
    text = (ROOT / "evals/run_eval.py").read_text("utf-8")
    assert "from evaluation.run import main" in text
    assert os.access(ROOT / "evals/run_eval.py", os.R_OK)
