"""Records of runs outside pytest (``docs/runs/*.json``) in the generated test report.

A real model call, an evaluation run or ``docker compose up`` leaves a record file. Only
such a file gives a scenario with ``evidence = "run"`` a status. The rules under test: no
record means NOT RUN, an outdated record means NOT RUN, and a record that cannot be
trusted stops the generator.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

import gen_test_results
from test_gen_test_results import CATALOG, Report, failed, junit_report, passed

ROOT = Path(__file__).parents[1]
RUN_CATALOG = (
    CATALOG
    + """
[[scenario]]
id = "EV-01"
section = "A"
title = "Accuracy"
expected = "At least 80%"
evidence = "run"
"""
)
PROMPT = "config/prompt.md"
UNCHANGED = "config/unchanged.md"  # a file that every record here depends on


def record(**changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "title": "Evaluation, test set, claude-sonnet-5-6",
        "recorded_at": "2026-12-23T20:19:02+03:00",
        "commit": "3569dfe",
        "command": "uv run python evals/run_eval.py --split test --live",
        "inputs": {UNCHANGED: hashlib.sha256(b"same").hexdigest()},
        "scenarios": {"EV-01": {"status": "PASS", "actual": "28 of 30 answers (93%)"}},
    }
    values.update(changes)
    return values


def generate(
    root: Path, *records: Any, junit: str | None = None, catalog: str = RUN_CATALOG
) -> Report:
    (root / "tests").mkdir(exist_ok=True)
    (root / "config").mkdir(exist_ok=True)
    (root / UNCHANGED).write_text("same", encoding="utf-8")
    (root / "tests/scenarios.toml").write_text(catalog, encoding="utf-8")
    (root / "junit.xml").write_text(junit or junit_report(passed("test_gw01_ok")), "utf-8")
    runs = root / "docs/runs"
    runs.mkdir(parents=True, exist_ok=True)
    for number, content in enumerate(records):
        text = content if isinstance(content, str) else json.dumps(content)
        (runs / f"run-{number}.json").write_text(text, encoding="utf-8")
    code = gen_test_results.main(["--root", str(root), "--junit", str(root / "junit.xml")])
    return Report(code, root / "docs/test-results.md")


def test_tr16_a_scenario_without_a_record_is_not_run(tmp_path: Path) -> None:
    report = generate(tmp_path)
    assert report.exit_code == 0
    assert report.row("EV-01")["status"] == "NOT RUN"
    assert report.row("EV-01")["actual"] == "No recorded run"


@pytest.mark.parametrize("status", ["PASS", "FAIL", "NOT RUN"])
def test_tr16_the_record_gives_the_status_and_says_where_it_comes_from(
    tmp_path: Path, status: str
) -> None:
    outcome = {"EV-01": {"status": status, "actual": "28 of 30 | answers"}}
    report = generate(tmp_path, record(scenarios=outcome))
    row = report.row("EV-01")
    assert row["status"] == status
    assert "28 of 30 \\| answers" in row["actual"]
    assert "2026-12-23" in row["actual"]
    assert "Evaluation, test set, claude-sonnet-5-6" in row["actual"]
    assert "3569dfe" in report.text
    assert "uv run python evals/run_eval.py --split test --live" in report.text


@pytest.mark.parametrize(
    ("first", "second", "together"),
    [
        ("PASS", "PASS", "PASS"),
        ("PASS", "FAIL", "FAIL"),
        ("PASS", "NOT RUN", "NOT RUN"),
        ("NOT RUN", "FAIL", "FAIL"),
    ],
)
def test_tr16_several_records_pass_only_together(
    tmp_path: Path, first: str, second: str, together: str
) -> None:
    records = [
        record(title=f"Run {name}", scenarios={"EV-01": {"status": status, "actual": name}})
        for name, status in (("one", first), ("two", second))
    ]
    row = generate(tmp_path, *records).row("EV-01")
    assert row["status"] == together
    assert "Run one" in row["actual"]
    assert "Run two" in row["actual"]


TWO_NEEDED = RUN_CATALOG + 'records = ["run-0", "run-1"]\n'


@pytest.mark.parametrize(
    ("statuses", "together"),
    [
        (["PASS"], "NOT RUN"),
        (["FAIL"], "FAIL"),
        (["PASS", "PASS"], "PASS"),
        (["PASS", "FAIL"], "FAIL"),
    ],
)
def test_tr16_a_scenario_that_needs_two_records_does_not_pass_with_one(
    tmp_path: Path, statuses: list[str], together: str
) -> None:
    records = [record(scenarios={"EV-01": {"status": s, "actual": "x"}}) for s in statuses]
    row = generate(tmp_path, *records, catalog=TWO_NEEDED).row("EV-01")
    assert row["status"] == together
    assert ("no record run-1" in row["actual"]) == (len(statuses) == 1)


@pytest.mark.parametrize(
    "line", ["records = []", 'records = "run-0"', "records = [1]", 'records = [" "]']
)
def test_tr18_the_needed_records_are_a_list_of_names(tmp_path: Path, line: str) -> None:
    assert generate(tmp_path, catalog=f"{RUN_CATALOG}{line}\n").exit_code == 2


def test_tr18_only_a_scenario_with_recorded_evidence_can_need_records(tmp_path: Path) -> None:
    catalog = RUN_CATALOG.replace('evidence = "run"', 'records = ["run-0"]')
    assert generate(tmp_path, catalog=catalog).exit_code == 2


def test_an_evaluation_counts_only_with_both_question_sets() -> None:
    catalog = gen_test_results.load_catalog(ROOT / "tests/scenarios.toml")
    needed = {scenario.id: scenario.records for scenario in catalog.scenarios if scenario.recorded}
    for number in (1, 2, 3, 4, 5, 8, 9):
        assert needed[f"EV-0{number}"] == ("evaluation-dev", "evaluation-test")


@pytest.mark.parametrize("case", [passed("test_ev01_unit"), failed("test_ev01_unit", "x")])
def test_tr16_a_pytest_test_cannot_stand_for_a_real_run(tmp_path: Path, case: str) -> None:
    report = generate(tmp_path, junit=junit_report(passed("test_gw01_ok"), case))
    assert report.exit_code == 2
    assert not report.path.exists()


def test_tr17_a_record_is_valid_while_its_inputs_are_unchanged(tmp_path: Path) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / PROMPT).write_text("version one", encoding="utf-8")
    digest = hashlib.sha256(b"version one").hexdigest()
    assert generate(tmp_path, record(inputs={PROMPT: digest})).status("EV-01") == "PASS"


@pytest.mark.parametrize("change", ["edited", "deleted"])
@pytest.mark.parametrize("status", ["PASS", "FAIL"])
def test_tr17_an_outdated_record_is_not_run(tmp_path: Path, change: str, status: str) -> None:
    (tmp_path / "config").mkdir()
    if change == "edited":
        (tmp_path / PROMPT).write_text("version two", encoding="utf-8")
    digest = hashlib.sha256(b"version one").hexdigest()
    outcome = {"EV-01": {"status": status, "actual": "28 of 30"}}
    row = generate(tmp_path, record(inputs={PROMPT: digest}, scenarios=outcome)).row("EV-01")
    assert row["status"] == "NOT RUN"
    assert "out of date" in row["actual"]
    assert "config/prompt.md" in row["actual"]


GOOD = {"status": "PASS", "actual": "x"}


@pytest.mark.parametrize(
    "broken",
    [
        "{not json",
        "[]",
        {**record(), "extra": 1},
        {key: value for key, value in record().items() if key != "commit"},
        record(title=" "),
        record(recorded_at="yesterday"),
        record(recorded_at="2026-12-23T20:19:02"),  # no time zone
        record(scenarios={}),
        record(scenarios={"EV-01": {"status": "PASSED", "actual": "x"}}),
        record(scenarios={"EV-01": {"status": "PASS", "actual": ""}}),
        record(scenarios={"EV-01": {"status": "PASS"}}),
        record(scenarios={"EV-99": GOOD}),
        record(scenarios={"GW-01": GOOD}),  # pytest checks this one
        record(inputs={}),  # nothing could ever make it out of date
        record(inputs={"config/prompt.md": "abc"}),
        record(inputs={"../outside": "0" * 64}),
        record(inputs={"/etc/hostname": "0" * 64}),
    ],
)
def test_tr18_a_record_that_cannot_be_trusted_stops_the_generator(
    tmp_path: Path, broken: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    old = generate(tmp_path).text
    report = generate(tmp_path, broken)
    assert report.exit_code == 2
    assert report.text == old
    assert "run-0.json" in capsys.readouterr().err


@pytest.mark.parametrize("value", ['"yes"', "true", '""'])
def test_tr18_the_catalog_knows_one_kind_of_evidence(tmp_path: Path, value: str) -> None:
    catalog = RUN_CATALOG.replace('evidence = "run"', f"evidence = {value}")
    assert generate(tmp_path, catalog=catalog).exit_code == 2


SOURCE = "src/tacticlens_ai"
ON_THE_WAY = {  # the code that a question passes before a model is asked, or refused
    f"{SOURCE}/api/assistant.py",
    f"{SOURCE}/assistant/service.py",
    f"{SOURCE}/gateway/config.py",
    f"{SOURCE}/gateway/cost.py",
    f"{SOURCE}/gateway/gateway.py",
    "config/models.toml",
}
WITH_A_MODEL = {f"{SOURCE}/gateway/{file}.py" for file in ("client", "llm")} | {
    f"{SOURCE}/tools/{file}.py" for file in ("base", "fake", "registry", "schemas")
}
WITH_THE_BACKEND = {
    f"{SOURCE}/{file}.py"
    for file in ("auth/backend", "auth/base", "tools/backend", "usage/postgres")
}


@pytest.mark.parametrize(
    ("name", "needed"),
    [
        # Asked on 2026-12-26, before there was a backend.
        ("e2e-01", ON_THE_WAY | WITH_A_MODEL | {f"{SOURCE}/usage/sqlite.py"}),
        ("e2e-02", ON_THE_WAY | WITH_A_MODEL | WITH_THE_BACKEND),
        (
            "e2e-03",
            ON_THE_WAY
            | WITH_THE_BACKEND
            | {f"{SOURCE}/gateway/errors.py", f"{SOURCE}/api/errors.py"},
        ),
    ],
)
def test_a_record_of_this_project_names_the_code_it_went_through(
    name: str, needed: set[str]
) -> None:
    data = json.loads((ROOT / f"docs/runs/{name}.json").read_text("utf-8"))
    assert set(data["inputs"]) >= needed
