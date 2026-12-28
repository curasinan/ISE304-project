"""The GitHub workflows of the AI layer, as far as a file can be checked without GitHub.

That a workflow runs at all is a scenario of its own and needs a real run on GitHub.
"""

import re
import shlex
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
import yaml
from coverage import Coverage

from evaluation.run import BELOW_THRESHOLD, _parser

ROOT = Path(__file__).parents[1]
# Only the files of the AI layer: a teammate's workflow can lie beside them and follows its
# own rules (docs/contracts.md, section 6).
FILES = sorted((ROOT / ".github/workflows").glob("ai-*.yml"))
PR, NIGHTLY, CI, AUDIT = "ai-eval-pr", "ai-eval-nightly", "ai-ci", "ai-audit"
# FR-43: below 80 % the build fails.
SOURCES = ["src/tacticlens_ai", "evals", "scripts", "ops/backend"]
TESTS_WITH_COVERAGE = (
    "uv run --locked pytest --cov --cov-fail-under=80 --cov-report=term-missing:skip-covered"
)


def load(name: str) -> dict[str, Any]:
    # BaseLoader: YAML 1.1 would read the key "on" as true.
    text = (ROOT / f".github/workflows/{name}.yml").read_text("utf-8")
    return yaml.load(text, Loader=yaml.BaseLoader)  # noqa: S506 - it builds only texts


def steps(name: str) -> list[dict[str, Any]]:
    (job,) = load(name)["jobs"].values()
    return job["steps"]


def evaluations(name: str) -> list[Any]:
    """The command lines of run_eval.py in a workflow, read by its own parser."""
    commands = [line for step in steps(name) for line in step.get("run", "").splitlines()]
    lines = [shlex.split(line.split("||")[0]) for line in commands if "run_eval.py" in line]
    return [_parser().parse_args(line[line.index("evals/run_eval.py") + 1 :]) for line in lines]


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_a_workflow_uses_fixed_actions_and_few_rights(path: Path) -> None:
    text = path.read_text("utf-8")
    used = re.findall(r"uses: (.+)", text)
    assert used
    for action in used:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+", action), action
    workflow = load(path.stem)
    assert workflow["permissions"] == {"contents": "read"}
    # It would hand the secrets to the code of a stranger's pull request.
    assert "pull_request_target" not in workflow["on"]
    assert all("timeout-minutes" in job for job in workflow["jobs"].values())


def test_a_pull_request_is_evaluated_with_the_cheap_model() -> None:
    assert set(load(PR)["on"]) == {"pull_request"}
    # With a path filter the check would be skipped, and GitHub counts skipped as passed.
    assert not load(PR)["on"]["pull_request"]
    paid = [e for e in evaluations(PR) if e.live]
    assert [(e.split, e.model) for e in paid] == [("dev", "cheap"), ("test", "cheap")]


def test_every_night_the_production_model_is_evaluated() -> None:
    assert set(load(NIGHTLY)["on"]) == {"schedule", "workflow_dispatch"}
    paid = [e for e in evaluations(NIGHTLY) if e.live]
    assert [(e.split, e.model) for e in paid] == [("dev", "primary"), ("test", "primary")]


@pytest.mark.parametrize("name", [PR, NIGHTLY])
def test_only_the_paid_steps_get_the_key_and_none_may_fail_in_silence(name: str) -> None:
    for step in steps(name):
        paid = "--live" in step.get("run", "")
        assert ("ANTHROPIC_API_KEY" in step.get("env", {})) == paid
        assert "continue-on-error" not in step
        if paid:
            assert "||" not in step["run"]
            # The second set is asked also when the first one was below its threshold.
            assert step["if"] == "${{ !cancelled() }}"
            assert "secrets" not in step["if"]


def test_every_pull_request_shows_that_wrong_answers_fail_the_build() -> None:
    (fault,) = [e for e in evaluations(PR) if e.fault]
    assert (fault.fault, fault.live) == ("wrong-answer", False)
    (script,) = [step["run"] for step in steps(PR) if "--fault" in step.get("run", "")]
    # Exactly "below the threshold": with 1, the code of a program that breaks, or with 2
    # the step would prove nothing.
    assert script.splitlines()[-1] == f'test "$code" -eq {BELOW_THRESHOLD}'


@pytest.mark.parametrize("name", [PR, NIGHTLY])
def test_an_evaluation_never_installs_other_versions_than_the_locked_ones(name: str) -> None:
    lines = [line for step in steps(name) for line in step.get("run", "").splitlines()]
    started = [line.strip() for line in lines if "uv run" in line]
    assert started
    assert all(line.startswith("uv run --locked ") for line in started)


# --- lint, tests and image --------------------------------------------------------------


def commands(name: str) -> list[str]:
    jobs = load(name)["jobs"].values()
    return [line.strip() for j in jobs for s in j["steps"] for line in s.get("run", "").split("\n")]


def test_lint_tests_and_the_image_build_run_without_any_secret() -> None:
    text = (ROOT / f".github/workflows/{CI}.yml").read_text("utf-8")
    assert "secrets" not in text
    # For the pull request, and for main after it was merged.
    assert load(CI)["on"] == {"pull_request": "", "push": {"branches": ["main"]}}
    for needed in (
        "uv run --locked ruff check .",
        "uv run --locked ruff format --check .",
        TESTS_WITH_COVERAGE,
        "python3 scripts/check_stack.py --without-ollama",
    ):
        assert needed in commands(CI), needed


def test_the_build_starts_every_container_but_the_large_model() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text("utf-8"))
    start = "docker compose up --build --detach --wait --wait-timeout 240 "
    (line,) = [line for line in commands(CI) if line.startswith(start)]
    # A service that is not named here is never started by the build, and nobody notices.
    named = line.removeprefix(start).split()
    assert sorted(named) == sorted(set(compose["services"]) - {"ollama", "ollama-pull"})


def test_the_tests_that_need_a_database_are_not_skipped_in_the_build() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text("utf-8"))
    job = load(CI)["jobs"]["test"]
    database = job["services"]["postgres"]
    # The version that the system runs with.
    assert database["image"] == compose["services"]["db"]["image"]
    # The steps start when it answers. While it prepares itself it answers on its socket only.
    assert "--health-cmd" in database["options"]
    assert "-h 127.0.0.1" in database["options"]

    (step,) = [s for s in job["steps"] if "pytest" in s.get("run", "")]
    address = urlsplit(step["env"]["TEST_POSTGRES_URL"])
    assert (address.scheme, address.hostname, address.username) == (
        "postgresql",
        "127.0.0.1",
        "postgres",
    )
    assert address.password == database["env"]["POSTGRES_PASSWORD"]
    assert database["ports"] == [f"{address.port}:5432"]


def test_the_coverage_counts_all_code_of_this_layer_and_none_of_the_tests() -> None:
    settings = Coverage(data_file=None, config_file=str(ROOT / "pyproject.toml"))
    assert settings.get_option("run:source") == SOURCES
    assert settings.get_option("run:branch") is True
    # Each of these would raise the number without a single new test.
    for left_out in ("run:omit", "run:include", "report:omit", "report:include"):
        assert not settings.get_option(left_out), left_out
    # pytest-cov compares the rounded number: without decimals, 79.5 % would pass.
    assert settings.get_option("report:precision") == 2


@pytest.mark.parametrize("source", SOURCES)
def test_a_file_that_no_test_imports_is_counted_too(source: str) -> None:
    # coverage finds such a file only when every folder below the source is a package.
    files = [f for f in (ROOT / source).rglob("*.py") if "node_modules" not in f.parts]
    assert files
    for folder in {file.parent for file in files} - {ROOT / source}:
        assert (folder / "__init__.py").is_file(), folder


def test_a_failure_in_the_build_is_never_hidden_and_nothing_is_published() -> None:
    text = "\n".join(commands(CI))
    assert "||" not in text
    assert "docker push" not in text
    assert "--push" not in text
    assert "continue-on-error" not in (ROOT / f".github/workflows/{CI}.yml").read_text("utf-8")


def test_the_alerts_are_tested_with_the_prometheus_that_is_shipped() -> None:
    (line,) = [line for line in commands(CI) if "promtool" in line]
    assert line == (
        "docker compose run --rm --no-deps --entrypoint promtool prometheus "
        "test rules /etc/prometheus/alerts.test.yml"
    )


def test_the_build_works_with_the_demo_data_of_the_backend() -> None:
    lines = commands(CI)
    order = [
        # First without backend/.env, as after a fresh clone (NFR-16), then with demo accounts.
        "python3 scripts/check_stack.py --without-ollama",
        'echo "DEMO_PASSWORD=$(openssl rand -hex 16)-1a" > backend/.env',
        "docker compose up --detach --wait --wait-timeout 120 backend",
        'docker compose logs backend | grep "Sample report made."',
        "python3 scripts/check_import.py",
        "uv run --locked python evals/run_real_tools.py",  # without --live: it costs nothing
    ]
    assert [line for line in lines if line in order] == order


def test_the_tests_that_need_promptfoo_are_not_skipped_in_the_build() -> None:
    installed = [line for line in commands(CI) if line.startswith("npm ")]
    assert installed == [line for line in commands(PR) if line.startswith("npm ")]


# --- known vulnerabilities in the packages ----------------------------------------------


def test_the_locked_packages_of_the_service_and_of_the_evaluation_are_audited() -> None:
    audits = {
        (step.get("working-directory", "."), step["run"].strip())
        for step in steps(AUDIT)
        if " audit " in step.get("run", "")
    }
    # Exactly these: nothing is left out with --ignore, --no-dev or --omit, and "||" hides
    # no result.
    assert audits == {
        (".", "uv audit --locked --preview-features audit-command"),
        ("evals", "npm audit --audit-level=high"),
    }
    for folder, lock in ((".", "uv.lock"), ("evals", "package-lock.json")):
        assert (ROOT / folder / lock).is_file()


def test_a_finding_in_one_audit_does_not_hide_the_other_or_the_result() -> None:
    text = (ROOT / f".github/workflows/{AUDIT}.yml").read_text("utf-8")
    assert "continue-on-error" not in text
    assert "secrets" not in text
    first, second = [step for step in steps(AUDIT) if " audit " in step.get("run", "")]
    assert "if" not in first
    assert second["if"] == "${{ !cancelled() }}"


def test_nothing_around_the_two_audits_switches_them_off() -> None:
    # A variable (UV_NO_DEV), a condition, another shell or another checkout would do that
    # while the two commands stay the same.
    workflow = load(AUDIT)
    (job,) = workflow["jobs"].values()
    assert set(workflow) == {"name", "on", "permissions", "concurrency", "jobs"}
    assert set(job) == {"name", "runs-on", "timeout-minutes", "steps"}
    action, audit = {"uses", "with"}, {"name", "run"}
    assert [set(step) for step in job["steps"]] == [
        *(action, action, action),
        *(audit, audit | {"if", "working-directory"}),
    ]
    assert job["steps"][0]["with"] == {"persist-credentials": "false"}
    # Without the branch in it, one pull request would cancel the audit of another.
    assert "${{ github.ref }}" in workflow["concurrency"]["group"]
    # Settings of the two programs that can leave out findings or packages.
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))
    assert "audit" not in project["tool"].get("uv", {})
    assert not (ROOT / "uv.toml").exists()
    assert not (ROOT / "evals/.npmrc").exists()


def test_the_audit_runs_on_every_pull_request_and_every_day() -> None:
    # A vulnerability becomes known without any change in this repository.
    assert set(load(AUDIT)["on"]) == {"pull_request", "schedule"}
    assert not load(AUDIT)["on"]["pull_request"]
    (night,) = load(AUDIT)["on"]["schedule"]
    assert re.fullmatch(r"\d+ \d+ \* \* \*", night["cron"])


def test_the_audit_has_a_uv_of_its_own() -> None:
    (setup,) = [step for step in steps(AUDIT) if "setup-uv" in step.get("uses", "")]
    # "uv audit" is experimental: another version may change what the command does.
    assert re.fullmatch(r"\d+\.\d+\.\d+", setup["with"]["version"])
    # The other workflows would get its cache, which holds no packages, in place of theirs.
    assert setup["with"]["enable-cache"] == "false"
