"""One run of the evaluation: from the command line to the exit code.

0: the run passed. 3: the run is complete and a share is below its threshold. 2: the run
could not start or is incomplete; the reason is printed. 1 is what Python itself ends with
when a program breaks, so it is never a result. A build fails on everything but 0.
"""

import argparse
import asyncio
import dataclasses
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from evaluation import promptfoo_hooks
from evaluation.checks import Case
from evaluation.config import EvaluationConfig, load_evaluation_config
from evaluation.dataset import Question, load_questions, team_names
from evaluation.gate import Attempt, Measure, Summary, read_attempts, summarise
from evaluation.host import build_host
from evaluation.stand_in import FAULTS, StandInModel
from tacticlens_ai.assistant import AssistantConfig
from tacticlens_ai.assistant.config import load_assistant_config
from tacticlens_ai.gateway import GatewayConfig, ModelConfig, load_gateway_config, with_ollama_at
from tacticlens_ai.gateway.cost import cost_micro_usd
from tacticlens_ai.gateway.errors import format_usd
from tacticlens_ai.gateway.llm import LLMClient
from tacticlens_ai.observability.tracing import LangfuseTracing, build_tracing
from tacticlens_ai.settings import Settings
from tacticlens_ai.usage import SqliteUsageStore

EVALS = Path(__file__).resolve().parents[1]
ROOT = EVALS.parent
OUTPUT = EVALS / "output"  # every run, ignored by git
RECORDS = ROOT / "docs" / "runs"  # runs that are evidence for docs/test-results.md
ENV_FILE: Path | None = ROOT / ".env"
CONFIG = ROOT / "config" / "evaluation.toml"
_NODE = ROOT / ".tools" / "node" / "bin"  # the local copy of Node.js, if there is one
_PROMPTFOO = EVALS / "node_modules" / ".bin" / "promptfoo"
_PROMPTFOO_COMPLETED = (0, 100)  # 100: at least one check failed

PASSED = 0
NO_RESULT = 2
BELOW_THRESHOLD = 3

# What decides how the model is asked. A recorded run is out of date when one of these
# files, or its question set, has changed.
ASKED_WITH = (
    "config/assistant.toml",
    "config/models.toml",
    "config/prompts/assistant_system.md",
    "evals/evaluation/host.py",
    "evals/evaluation/library.py",
    "src/tacticlens_ai/assistant/grounding.py",
    "src/tacticlens_ai/assistant/service.py",
    "src/tacticlens_ai/gateway/client.py",
    "src/tacticlens_ai/gateway/gateway.py",
    "src/tacticlens_ai/gateway/llm.py",
    "src/tacticlens_ai/tools/base.py",
    "src/tacticlens_ai/tools/fake.py",
    "src/tacticlens_ai/tools/fixtures/matches.json",
    "src/tacticlens_ai/tools/registry.py",
    "src/tacticlens_ai/tools/schemas.py",
)
# What decides how an answer is graded.
GRADED_WITH = (
    "config/evaluation.toml",
    "evals/evaluation/checks.py",
    "evals/evaluation/dataset.py",
    "evals/evaluation/gate.py",
)


class CannotRun(Exception):
    """The run cannot start. The text says why and what to do."""


@dataclass(frozen=True)
class Options:
    split: str
    model: str
    repeats: int
    live: bool
    record: bool
    fault: str | None
    cap_micro_usd: int


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        if arguments.regrade is not None:
            return regrade(arguments.regrade, record=arguments.record)
        return asyncio.run(_stoppable(_options(arguments)))
    except (CannotRun, ValueError, OSError) as error:
        print(f"The evaluation did not run: {error}", file=sys.stderr)
    except asyncio.CancelledError:
        print("The evaluation was stopped before its end.", file=sys.stderr)
    return NO_RESULT


async def _stoppable(options: Options) -> int:
    """Run, and clean up when the process is told to end (a closed terminal, a job that is
    cancelled): stop promptfoo, remove the private folder, write down what was spent."""
    task = asyncio.current_task()
    if task is not None:
        for number in (signal.SIGTERM, signal.SIGHUP):
            asyncio.get_running_loop().add_signal_handler(number, task.cancel)
    return await run(options)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_eval.py", description="Evaluates the analyst assistant with one question set."
    )
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--split", choices=("dev", "test"), help="the question set")
    what.add_argument(
        "--regrade", type=Path, metavar="DIR", help="grade a finished run again; asks no model"
    )
    parser.add_argument("--model", default="cheap", help="model alias (default: cheap)")
    parser.add_argument("--repeat", type=int, help="how often each question is asked")
    parser.add_argument(
        "--live",
        action="store_true",
        help="ask the real model, which costs money; without it a scripted stand-in answers",
    )
    parser.add_argument("--max-cost-usd", type=_usd, help="a lower cost cap for this run")
    parser.add_argument("--record", action="store_true", help="keep the result in docs/runs/")
    parser.add_argument("--fault", choices=FAULTS, help="dry run only: let something go wrong")
    return parser


def _usd(text: str) -> Decimal:
    try:
        amount = Decimal(text)
    except InvalidOperation:
        amount = Decimal("nan")
    if not amount.is_finite() or amount < 0:
        raise argparse.ArgumentTypeError(f"{text!r} is not an amount like 0.02")
    return amount


def _settings() -> Settings:
    return Settings(_env_file=ENV_FILE)


def _other_settings(settings: Settings) -> list[str]:
    """The variables that name another configuration than the one in the repository."""
    fields = Settings.model_fields
    return [
        str(fields[name].validation_alias)
        for name in ("gateway_config", "assistant_config")
        if getattr(settings, name) != fields[name].default
    ]


def _require_evidence(*, live: bool, model: str, repeats: int, other_settings: list[str]) -> None:
    """Only a run that says something about the system that the users get is recorded."""
    production = load_assistant_config(ROOT / "config" / "assistant.toml").model
    configured = load_evaluation_config(CONFIG).repeats
    missing = []
    if not live:
        missing.append("a run with --live")
    if model != production:
        missing.append(f"--model {production}, the model that answers the users")
    if repeats < configured:
        missing.append(f"at least {configured} repetitions")
    if other_settings:
        missing.append(f"the settings of the repository ({', '.join(other_settings)} is set)")
    if missing:
        raise CannotRun(f"--record keeps a result as evidence. That needs {'; '.join(missing)}.")


def _options(arguments: argparse.Namespace) -> Options:
    config = load_evaluation_config(CONFIG)
    configured = config.cap_usd.get(arguments.model)
    if configured is None:
        raise CannotRun(f"{CONFIG.name} has no cost cap for the model {arguments.model!r}.")
    cap = arguments.max_cost_usd if arguments.max_cost_usd is not None else configured
    if cap > configured:
        raise CannotRun(f"--max-cost-usd can only lower the cap of {configured} US dollars.")
    if arguments.fault and arguments.live:
        raise CannotRun("--fault is for dry runs; it cannot be combined with --live.")
    repeats = arguments.repeat if arguments.repeat is not None else config.repeats
    if arguments.record:
        _require_evidence(
            live=arguments.live,
            model=arguments.model,
            repeats=repeats,
            other_settings=_other_settings(_settings()),
        )
    return Options(
        split=arguments.split,
        model=arguments.model,
        repeats=repeats,
        live=arguments.live,
        record=arguments.record,
        fault=arguments.fault,
        cap_micro_usd=int(cap * 1_000_000),
    )


# --- one run ------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Setup:
    """Everything that is read before the first question."""

    config: EvaluationConfig
    gateway_config: GatewayConfig
    assistant_config: AssistantConfig
    questions: list[Question]
    model: ModelConfig
    estimate_micro_usd: int
    client: LLMClient
    usage_db: Path | None  # None: a dry run spends nothing and records nothing
    other_settings: list[str]
    tracing: LangfuseTracing | None  # None too when the keys of Langfuse are not set


def _set_up(options: Options) -> _Setup:
    if options.repeats < 1:
        raise CannotRun("--repeat has to be at least 1.")
    if promptfoo_command() is None:
        raise CannotRun("promptfoo is not installed; evals/README.md says how to install it.")
    settings = _settings()
    config = load_evaluation_config(CONFIG)
    gateway_config = load_gateway_config(ROOT / settings.gateway_config)
    if settings.ollama_url is not None:
        gateway_config = with_ollama_at(gateway_config, settings.ollama_url)
    model = gateway_config.models[options.model]
    questions = load_questions(_dataset(options.split))
    asked = len(questions) * options.repeats
    estimate = estimate_micro_usd(model, asked, config)
    if estimate > options.cap_micro_usd:
        raise CannotRun(
            f"{asked} questions on {options.model} are expected to cost {format_usd(estimate)} "
            f"US dollars, more than the cap of {format_usd(options.cap_micro_usd)}."
        )
    client: LLMClient
    if options.live:
        if settings.anthropic_api_key is None and not model.free:
            raise CannotRun(
                "ANTHROPIC_API_KEY is not set. Put it into .env, or into the secrets of the "
                "GitHub repository for a workflow."
            )
        # Imported here: LiteLLM is slow to import, and a dry run does not need it.
        from tacticlens_ai.gateway.client import LiteLLMClient

        client = LiteLLMClient(gateway_config, anthropic_api_key=settings.anthropic_api_key)
    else:
        client = StandInModel(questions, fault=options.fault)
    return _Setup(
        config=config,
        gateway_config=gateway_config,
        assistant_config=load_assistant_config(ROOT / settings.assistant_config),
        questions=questions,
        model=model,
        estimate_micro_usd=estimate,
        client=client,
        usage_db=ROOT / settings.usage_db if options.live else None,
        other_settings=_other_settings(settings),
        tracing=build_tracing(settings) if options.live else None,
    )


def estimate_micro_usd(model: ModelConfig, questions: int, config: EvaluationConfig) -> int:
    tokens = config.expected_tokens_per_question
    return questions * cost_micro_usd(model, input_tokens=tokens.input, output_tokens=tokens.output)


async def run(options: Options) -> int:
    setup = _set_up(options)
    started_at = datetime.now().astimezone()
    kind = "" if options.live else "-dry-run"
    name = f"{started_at:%Y%m%d-%H%M%S}-{options.split}-{options.model}{kind}"
    directory = OUTPUT / name
    directory.mkdir(parents=True)
    print(
        f"Asking {len(setup.questions)} questions {options.repeats} times: "
        f"{setup.model.litellm_model if options.live else 'scripted stand-in, DRY RUN'}, "
        f"cost cap {format_usd(options.cap_micro_usd)} US dollars",
        flush=True,
    )
    if setup.tracing is not None:
        # As the service does it, but before the first question: every call is linked.
        prompt, text = setup.assistant_config.prompt, setup.assistant_config.system_prompt
        await asyncio.to_thread(setup.tracing.link_prompt, prompt, text)
    details = {
        "split": options.split,
        "model": options.model,
        "provider_model": setup.model.litellm_model.split("/", 1)[-1],
        "repeats": options.repeats,
        "live": options.live,
        "fault": options.fault,
        "other_settings": setup.other_settings,
        "started_at": started_at.isoformat(timespec="seconds"),
        "commit": _commit(),
        "command": f"uv run python evals/run_eval.py --split {options.split} "
        f"--model {options.model} --repeat {options.repeats}"
        + (" --live" if options.live else "")
        + (f" --fault {options.fault}" if options.fault else ""),
        "cap_micro_usd": options.cap_micro_usd,
        "asked_with": digests([*ASKED_WITH, str(_dataset(options.split).relative_to(ROOT))]),
    }

    # A folder that only this user can open: the socket gives access to a paid model.
    with tempfile.TemporaryDirectory(prefix="tacticlens-eval-") as private:
        folder = Path(private)
        host = await build_host(
            client=setup.client,
            store=SqliteUsageStore(setup.usage_db or folder / "usage.sqlite3"),
            gateway_config=setup.gateway_config,
            assistant_config=setup.assistant_config,
            questions=setup.questions,
            model=options.model,
            cap_micro_usd=options.cap_micro_usd,
            monthly_micro_usd=int(setup.config.monthly_budget_usd * 1_000_000),
            sleep=asyncio.sleep if options.live else _no_wait,
            observers=[] if setup.tracing is None else [setup.tracing],
        )
        write_cases(_cases(setup.questions, setup.assistant_config), folder / "cases.json")
        server = await asyncio.start_unix_server(host.handle, path=folder / "host.sock")
        try:
            ended = await start_promptfoo(options, setup.config, folder, directory)
        finally:
            server.close()
            await host.stop()
            details["spent_micro_usd"] = host.client.spent_micro_usd
            _write_json(directory / "run.json", details)
            # Last: it can take some seconds, and a signal may end the program meanwhile.
            if setup.tracing is not None:
                await asyncio.to_thread(setup.tracing.close)
    if ended is not None:
        raise CannotRun(f"{ended} Its output is in {directory / 'promptfoo.log'}.")
    return _finish(directory, record=options.record)


async def _no_wait(_: float) -> None:
    """A dry run does not wait between two tries of a provider that is not there."""


async def start_promptfoo(
    options: Options, config: EvaluationConfig, folder: Path, directory: Path
) -> str | None:
    """Run promptfoo to its end. Returns what went wrong, or None."""
    command = [
        *(promptfoo_command() or []),
        "eval",
        *("--config", str(EVALS / f"promptfooconfig.{options.split}.yaml")),
        *("--repeat", str(options.repeats)),
        *("--max-concurrency", str(config.concurrency)),
        *("--output", str(directory / "results.json")),
        # Always ask again, keep no copy in a database, upload nothing.
        *("--no-cache", "--no-write", "--no-share", "--no-table", "--no-progress-bar"),
    ]
    with (directory / "promptfoo.log").open("wb") as log:
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=EVALS,
            env=subprocess_environment(os.environ, folder),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=log,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,  # so that its Python workers can be stopped with it
        )
        try:
            async with asyncio.timeout(config.run_timeout_seconds):
                code = await process.wait()
        except TimeoutError:
            return f"promptfoo was stopped after {config.run_timeout_seconds:.0f} seconds."
        finally:
            if process.returncode is None:
                os.killpg(process.pid, signal.SIGKILL)
                await process.wait()
    if code not in _PROMPTFOO_COMPLETED:
        return f"promptfoo ended with exit code {code}."
    return None


def promptfoo_command() -> list[str] | None:
    """How to start promptfoo, or None when it or Node.js is not installed."""
    node = shutil.which("node", path=_search_path(os.environ))
    return [str(_PROMPTFOO)] if _PROMPTFOO.is_file() and node else None


def _search_path(environment: Mapping[str, str]) -> str:
    return f"{_NODE}{os.pathsep}{environment.get('PATH', os.defpath)}"


def subprocess_environment(parent: Mapping[str, str], folder: Path) -> dict[str, str]:
    """The environment of promptfoo: a short list without any key or token.

    That keeps a key out of promptfoo's own log and results. It is no wall: promptfoo runs
    as the same user, who can read .env and the environment of this process. What limits a
    key that gets lost is its spend limit at the provider (evals/README.md).
    """
    passed_on = {name: parent[name] for name in ("LANG", "LC_ALL", "TMPDIR") if name in parent}
    return passed_on | {
        "PATH": _search_path(parent),
        "HOME": str(folder),
        "PYTHONPATH": str(EVALS),
        "PROMPTFOO_PYTHON": sys.executable,
        "PROMPTFOO_CONFIG_DIR": str(folder / "promptfoo"),
        "PROMPTFOO_DISABLE_TELEMETRY": "1",
        "PROMPTFOO_DISABLE_UPDATE": "1",
        "PROMPTFOO_DISABLE_REMOTE_GENERATION": "1",
        "FORCE_COLOR": "0",
        promptfoo_hooks.SOCKET: str(folder / "host.sock"),
        promptfoo_hooks.CASES: str(folder / "cases.json"),
    }


# --- after the run --------------------------------------------------------------------------


def regrade(directory: Path, *, record: bool) -> int:
    """Grade a finished run again, for example after a check was corrected."""
    details = _read_details(directory)
    if record:
        names = ("live", "model", "repeats", "other_settings")
        _require_evidence(**{name: details[name] for name in names})
    return _finish(directory, record=record)


def _finish(directory: Path, *, record: bool) -> int:
    details = _read_details(directory)
    attempts = read_attempts(directory / "results.json")
    questions = load_questions(_dataset(details["split"]))
    summary = grade_run(questions, attempts, repeats=details["repeats"])
    report = render(details, summary, attempts)
    (directory / "report.md").write_text(report, encoding="utf-8")
    print(report)
    if page := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(page).open("a", encoding="utf-8") as file:
            file.write(report + "\n")
    if record:
        RECORDS.mkdir(parents=True, exist_ok=True)
        path = RECORDS / f"evaluation-{details['split']}.json"
        _write_json(path, _record(details, summary, attempts))
        print(f"Recorded in {path}")
    if not summary.complete:
        return NO_RESULT
    return PASSED if summary.passed else BELOW_THRESHOLD


def grade_run(
    questions: Sequence[Question], attempts: Sequence[Attempt], *, repeats: int
) -> Summary:
    assistant = load_assistant_config(ROOT / _settings().assistant_config)
    cases = _cases(questions, assistant)
    return summarise(cases, attempts, repeats=repeats, config=load_evaluation_config(CONFIG))


def render(details: dict[str, Any], summary: Summary, attempts: Sequence[Attempt]) -> str:
    verdict = "PASSED" if summary.passed else "FAILED" if summary.complete else "INCOMPLETE"
    model = details["provider_model"] if details["live"] else "scripted stand-in"
    lines = [f"# Evaluation, {details['split']} set, {model}: {verdict}", ""]
    if not details["live"]:
        lines += [
            "DRY RUN: a script wrote the answers. This says that the evaluation works, and "
            "nothing about a model.",
            "",
        ]
    if fault := details.get("fault"):
        lines += [f"Something was made to go wrong on purpose: --fault {fault}.", ""]
    lines += ["| Scenario | Measure | Result | Needed | Status |", "|---|---|---|---|---|"]
    lines += [
        f"| {m.scenario} | {m.name} | {_share(m)} | {_percent(m.threshold)} | {_word(m)} |"
        for m in summary.measures
    ]
    cost = format_usd(details["spent_micro_usd"])
    lines += [
        "",
        f"Cost: {cost} of at most {format_usd(details['cap_micro_usd'])} US dollars"
        + ("" if details["live"] else " (what the same tokens would cost; nothing was paid)")
        + ".",
    ]
    if times := _answer_times(attempts):
        lines.append(f"Answer time: {times}.")
    if summary.problems:
        lines += ["", "## Why the run is incomplete", ""]
        lines += [f"- {problem}" for problem in summary.problems]
    if summary.failures:
        lines += ["", "## Answers that failed a check", ""]
        lines += [
            f"- {f.question_id}, repetition {f.repeat + 1}: {f.reason}. "
            f"Answer: {json.dumps(f.answer, ensure_ascii=False)}"
            for f in summary.failures
        ]
    held_back = [
        f"- {a.question_id}, repetition {a.repeat + 1}: {json.dumps(draft, ensure_ascii=False)}"
        for a in attempts
        if a.given is not None
        for draft in a.given["held_back"]
    ]
    if held_back:
        lines += ["", "## Drafts that the assistant's own checks held back", "", *held_back]
    return "\n".join(lines) + "\n"


def _record(
    details: dict[str, Any], summary: Summary, attempts: Sequence[Attempt]
) -> dict[str, Any]:
    """The run in the form that scripts/gen_test_results.py reads."""
    scenarios = {}
    for measure in summary.measures:
        status = {True: "PASS", False: "FAIL", None: "NOT RUN"}[measure.ok]
        actual = f"{_share(measure)}, needed {_percent(measure.threshold)}"
        if measure.scenario == "EV-09" and (times := _answer_times(attempts)):
            actual += f"; {times}"
        if not summary.complete:
            status = "NOT RUN"
            actual = f"The run is incomplete: {summary.problems[0]}"
        scenarios[measure.scenario] = {"status": status, "actual": actual}
    return {
        "title": f"Evaluation, {details['split']} set, {details['provider_model']}",
        "recorded_at": details["started_at"],
        "commit": details["commit"],
        "command": details["command"],
        "inputs": details["asked_with"] | digests(GRADED_WITH),
        "scenarios": scenarios,
    }


def _percent(share: Decimal) -> str:
    return f"{share * 100:.0f}%"


def _share(measure: Measure) -> str:
    if measure.total == 0:
        return "not measured"
    # Rounded down: 79.9 % is not 80 %.
    return f"{measure.passed} of {measure.total} ({100 * measure.passed // measure.total}%)"


def _word(measure: Measure) -> str:
    word = {True: "ok", False: "BELOW", None: "not measured"}[measure.ok]
    return word if measure.gates else f"{word} (does not decide)"


def _answer_times(attempts: Sequence[Attempt]) -> str:
    times = sorted(a.given["latency_ms"] for a in attempts if a.given is not None)
    if not times:
        return ""
    # The smallest time that this share of the answers does not exceed.
    median, ninety = (times[-(-len(times) * share // 100) - 1] / 1000 for share in (50, 90))
    return (
        f"half within {median:.1f} s, 90% within {ninety:.1f} s, slowest {times[-1] / 1000:.1f} s"
    )


# --- small helpers ----------------------------------------------------------------------------


def _dataset(split: str) -> Path:
    return EVALS / "datasets" / f"{split}.yaml"


def _cases(questions: Sequence[Question], assistant: AssistantConfig) -> list[Case]:
    names = team_names()
    return [
        question.case(names[question.match_id], assistant.system_prompt) for question in questions
    ]


def write_cases(cases: Sequence[Case], path: Path) -> None:
    _write_json(path, [dataclasses.asdict(case) for case in cases])


def digests(names: Iterable[str]) -> dict[str, str]:
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in names}


def _commit() -> str:
    try:
        done = subprocess.run(
            ["git", "describe", "--always", "--dirty"],  # noqa: S607
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return done.stdout.strip()


def _read_details(directory: Path) -> dict[str, Any]:
    try:
        details: dict[str, Any] = json.loads((directory / "run.json").read_text("utf-8"))
    except (OSError, ValueError) as error:
        raise CannotRun(f"{directory} holds no finished run ({type(error).__name__}).") from error
    return details


def _write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
