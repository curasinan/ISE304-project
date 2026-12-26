"""Generate docs/test-results.md from the scenario catalog and a real test run.

Usage, from the repository root::

    uv run python scripts/gen_test_results.py

The generator runs pytest itself in the project directory and then writes the
report. With ``--junit FILE`` it reads an existing pytest JUnit report instead;
the report then says that the generator could not check what that file covers.

A test is linked to a scenario through its name: ``test_gw01_...`` belongs to
``GW-01``. A scenario is PASS only if at least one linked test ran and every
linked test passed. A failed test is never dropped: one that belongs to no
scenario is listed at the end of the report.

What pytest cannot show (a real model call, an evaluation run, docker compose)
has ``evidence = "run"`` in the catalog. Such a scenario takes its status from
the records in ``docs/runs/*.json`` and from nothing else. A record names the
files its run depended on with their SHA-256; when one of them has changed, the
record is out of date and counts as NOT RUN.

"The suite" is what pytest collects with the project's own configuration
(``testpaths``, file and function patterns, ``conftest.py``). Within that, a run
is refused when the generator can see that it is incomplete: a collection error,
a module skipped at collection, deselected tests, an option that narrows the run
(``--lf``, ``--sw``, ``--ignore``, test paths in ``addopts``), or collected tests
that did not run to the end. To see this, the generator loads this module into
the pytest run as a plugin (the hooks at the end of the file).

Exit status: 0 when the report was written, even if it contains failures;
2 when no truthful report could be written. In that case the existing report is
left as it was.
"""

import argparse
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

PASSED = "PASS"
FAILED = "FAIL"
NOT_RUN = "NOT RUN"

_SCENARIO_ID = re.compile(r"[A-Z][A-Z0-9]*-[0-9]{2}")
_SCENARIO_FIELDS = ("id", "section", "title", "expected")
_RECORDED = "run"  # the one value of the optional field "evidence"
_RECORD_FIELDS = ("title", "recorded_at", "commit", "command", "inputs", "scenarios")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_MAX_DETAIL_LENGTH = 200
_SEVERITY = {"passed": 0, "skipped": 1, "xfailed": 1, "failed": 2}
_COLLECTION_MESSAGES = ("collection failure", "collection skipped")
_PYTEST_EXIT_CODES = {
    2: "the run was interrupted, for example by an error while collecting tests",
    3: "internal error in pytest",
    4: "pytest could not start: usage or configuration error",
    5: "no tests were collected",
}
_UNLINKED_HEADING = "Failed tests that belong to no scenario"
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")
# Shell settings that would change what the generator's own pytest run checks.
_SHELL_SETTINGS_NOT_PASSED_ON = ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTHONOPTIMIZE")
_PROBE_ENVIRONMENT_VARIABLE = "GEN_TEST_RESULTS_PROBE"
# pytest options (attribute name, spelling) that leave out a part of the suite without
# reporting the tests as deselected.
_NARROWING_OPTIONS = (
    ("lf", "--lf"),
    ("stepwise", "--sw"),
    ("ignore", "--ignore"),
    ("ignore_glob", "--ignore-glob"),
)


class ReportError(Exception):
    """The catalog or the test run cannot be turned into a truthful report."""


@dataclass(frozen=True)
class Scenario:
    id: str
    section: str
    title: str
    expected: str
    recorded: bool = False  # only a record in docs/runs/ can give it a status
    records: tuple[str, ...] = ()  # files in docs/runs/ that it needs, without ".json"


@dataclass(frozen=True)
class Catalog:
    section_titles: dict[str, str]
    scenarios: list[Scenario]


@dataclass(frozen=True)
class Outcome:
    """What happened to one test in the recorded run."""

    module: str  # the JUnit classname: module path, plus the class for test methods
    name: str
    result: str  # "passed", "failed", "skipped" or "xfailed"
    detail: str


@dataclass(frozen=True)
class Run:
    timestamp: str
    source: str  # one Markdown sentence saying where the results came from
    outcomes: list[Outcome]


@dataclass(frozen=True)
class Record:
    """One run outside pytest, as its record file describes it."""

    name: str  # its file name without ".json"
    title: str
    recorded_at: datetime
    commit: str
    command: str
    changed_inputs: tuple[str, ...]  # files the run depended on that are different now
    scenarios: dict[str, tuple[str, str]]  # scenario ID -> (status, what was observed)


@dataclass(frozen=True)
class Links:
    by_scenario: dict[str, list[Outcome]]
    failures_outside_scenarios: list[Outcome]


# --- catalog --------------------------------------------------------------------


def load_catalog(path: Path) -> Catalog:
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except tomllib.TOMLDecodeError as error:
        raise ReportError(f"{path} is not valid TOML: {error}") from error
    except UnicodeDecodeError as error:
        raise ReportError(f"{path} is not valid UTF-8 text: {error}") from error

    unknown = sorted(set(data) - {"sections", "scenario"})
    if unknown:
        raise ReportError(f"{path} has unknown top-level entries: {', '.join(unknown)}")
    sections = data.get("sections", {})
    if not isinstance(sections, dict) or not all(
        isinstance(title, str) and title.strip() for title in sections.values()
    ):
        raise ReportError(f"[sections] in {path} must map each section key to a title")
    entries = data.get("scenario", [])
    if not isinstance(entries, list) or not entries:
        raise ReportError(f"{path} has no [[scenario]] entries")

    scenarios: list[Scenario] = []
    seen: set[str] = set()
    for entry in entries:
        scenario = _scenario_from(entry)
        if not _SCENARIO_ID.fullmatch(scenario.id):
            raise ReportError(f"scenario id {scenario.id!r} does not look like 'GW-01'")
        if scenario.id in seen:
            raise ReportError(f"scenario id {scenario.id} appears more than once in the catalog")
        if scenario.section not in sections:
            raise ReportError(
                f"scenario {scenario.id} names section {scenario.section!r}, "
                "which is not listed under [sections]"
            )
        seen.add(scenario.id)
        scenarios.append(scenario)

    _reject_ambiguous_prefixes(scenarios)
    return Catalog(section_titles=dict(sections), scenarios=scenarios)


def _scenario_from(entry: object) -> Scenario:
    if not isinstance(entry, dict):
        raise ReportError(f"catalog entry {entry!r} is not a [[scenario]] table")
    unknown = sorted(set(entry) - {*_SCENARIO_FIELDS, "evidence", "records"})
    if unknown:
        raise ReportError(f"catalog entry {entry!r} has unknown keys: {', '.join(unknown)}")
    for field in _SCENARIO_FIELDS:
        value = entry.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ReportError(f"catalog entry {entry!r} needs a non-empty text field {field!r}")
    if entry.get("evidence", _RECORDED) != _RECORDED:
        raise ReportError(f"catalog entry {entry!r}: evidence can only be {_RECORDED!r}")
    records = entry.get("records", [])
    if "records" in entry and not (
        "evidence" in entry
        and isinstance(records, list)
        and records
        and all(isinstance(name, str) and name.strip() for name in records)
    ):
        raise ReportError(
            f"catalog entry {entry!r}: records is a list of record names, for a scenario "
            f"with evidence = {_RECORDED!r}"
        )
    fields = {field: entry[field] for field in _SCENARIO_FIELDS}
    return Scenario(**fields, recorded="evidence" in entry, records=tuple(records))


def _prefix(scenario_id: str) -> str:
    return scenario_id.rsplit("-", 1)[0]


def _reject_ambiguous_prefixes(scenarios: Sequence[Scenario]) -> None:
    """``A-10`` and ``A1-0x`` would both claim the test name ``test_a10_...``."""
    prefixes = sorted({_prefix(scenario.id) for scenario in scenarios})
    for shorter in prefixes:
        for longer in prefixes:
            if re.fullmatch(re.escape(shorter) + r"\d+", longer):
                raise ReportError(
                    f"scenario prefixes {shorter} and {longer} cannot be told apart in test names"
                )


# --- test run -------------------------------------------------------------------


def run_suite(root: Path) -> Run:
    """Run pytest in ``root``, make sure the run was complete, and read its results."""
    if not root.is_dir():
        raise ReportError(f"{root} is not a directory")
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in _SHELL_SETTINGS_NOT_PASSED_ON
    }
    # The child run imports this module as a plugin (see the hooks at the end of the file).
    this_module = Path(__file__).resolve()
    environment["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(this_module.parent), environment.get("PYTHONPATH")])
    )
    with tempfile.TemporaryDirectory() as scratch:
        junit_path = Path(scratch) / "junit.xml"
        probe_path = Path(scratch) / "probe.json"
        environment[_PROBE_ENVIRONMENT_VARIABLE] = str(probe_path)
        command = [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            this_module.stem,
            f"--junitxml={junit_path}",
            # Overrides a "stop on first failure" setting in the project configuration.
            "--maxfail=0",
            # An expected failure that passes is a failure, not a pass.
            "-o",
            "strict_xfail=true",
        ]
        completed = subprocess.run(  # noqa: S603 - fixed command, no shell
            command,
            cwd=root,
            env=environment,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        output = [*completed.stdout.splitlines()[-15:], *completed.stderr.splitlines()[-15:]]
        last_output = "\n".join(line for line in output if line.strip())
        if completed.returncode not in (0, 1):
            meaning = _PYTEST_EXIT_CODES.get(completed.returncode, "unexpected exit code")
            raise ReportError(
                f"pytest ended with exit code {completed.returncode} ({meaning}), "
                f"so there is no complete run to report. Its last output:\n{last_output}"
            )
        if not (probe_path.is_file() and junit_path.is_file()):
            raise ReportError(
                f"pytest ended (exit code {completed.returncode}) without writing its results, "
                f"so there is no complete run to report. Its last output:\n{last_output}"
            )
        facts = json.loads(probe_path.read_text(encoding="utf-8"))
        _require_complete_run(facts)
        source = (
            "The generator ran pytest itself in the project directory "
            f"(exit code {completed.returncode}): {facts['collected']} tests were collected "
            "and every one of them ran to the end."
        )
        return read_junit(junit_path, source)


def _require_complete_run(facts: dict) -> None:
    """Refuse a run of which the probe saw that it left tests out or stopped early."""
    if facts["narrowing_options"]:
        raise ReportError(
            "the pytest configuration narrows the run with "
            + ", ".join(facts["narrowing_options"])
            + ", so the run is incomplete. Remove the option; mark single tests with skip instead."
        )
    if facts["paths_in_options"]:
        raise ReportError(
            "the pytest configuration passes test paths as options (addopts), so only a part "
            "of the suite may have run. Name the test directories with the testpaths setting."
        )
    if facts["deselected"]:
        raise ReportError(
            f"{facts['deselected']} tests were deselected, so the run is incomplete. Remove the "
            "selection (-k, -m, --deselect) from the pytest configuration and mark single "
            "tests with skip instead."
        )
    if facts["collected"] == 0:
        raise ReportError("no tests were collected, so there is nothing to report")
    if facts["finished"] != facts["collected"]:
        raise ReportError(
            f"{facts['collected']} tests were collected but only {facts['finished']} ran to the "
            "end, so the run is incomplete. Either the run was stopped early or an option kept "
            "the tests from running (--setup-only, --collect-only)."
        )


def read_junit(path: Path, source: str) -> Run:
    """Read a pytest JUnit report. Refuses a report of a run that skipped whole modules."""
    try:
        # The file was written by pytest in this run or chosen by the user with --junit.
        # The standard-library parser fetches no external entities.
        root = ET.parse(path).getroot()  # noqa: S314
    except ET.ParseError as error:
        raise ReportError(f"{path.name} is not a readable JUnit report: {error}") from error
    if root.tag not in ("testsuites", "testsuite"):
        raise ReportError(f"{path.name} is not a pytest JUnit report (root element <{root.tag}>)")
    suite = root if root.tag == "testsuite" else root.find("testsuite")
    timestamp = _timestamp_of(suite.get("timestamp", "") if suite is not None else "")

    merged: dict[tuple[str, str], Outcome] = {}
    not_collected: list[str] = []
    for case in root.iter("testcase"):
        outcome = _outcome_from(case)
        if not outcome.name:
            not_collected.append("a record without a test name (the run was cut short)")
            continue
        if not outcome.module or outcome.detail in _COLLECTION_MESSAGES:
            not_collected.append(f"{outcome.name} ({outcome.detail or 'no test was run'})")
            continue
        key = (outcome.module, outcome.name)
        merged[key] = _worse(merged[key], outcome) if key in merged else outcome
    if not_collected:
        raise ReportError(
            "the run is incomplete, the result file holds records that are not tests: "
            + ", ".join(not_collected)
            + ". Fix the module, or skip single tests instead of the whole module."
        )
    return Run(timestamp=timestamp, source=source, outcomes=list(merged.values()))


def _timestamp_of(text: str) -> str:
    """Return the text if it is a timestamp; nothing else is copied into the report."""
    try:
        datetime.fromisoformat(text)
    except ValueError:
        return "unknown time"
    return text


def _outcome_from(case: ET.Element) -> Outcome:
    module = case.get("classname", "")
    name = case.get("name", "")
    problems = [*case.findall("failure"), *case.findall("error")]
    skip = case.find("skipped")
    if problems:
        detail = "; ".join(_first_line(problem.get("message", "")) for problem in problems)
        return Outcome(module, name, "failed", detail)
    if skip is not None:
        result = "xfailed" if skip.get("type") == "pytest.xfail" else "skipped"
        return Outcome(module, name, result, _first_line(skip.get("message", "")))
    return Outcome(module, name, "passed", "")


def _worse(first: Outcome, second: Outcome) -> Outcome:
    """Merge two records of the same test, e.g. a passed call and a failed teardown."""
    if first.result == second.result == "failed":
        return replace(first, detail=f"{first.detail}; {second.detail}")
    return second if _SEVERITY[second.result] > _SEVERITY[first.result] else first


def _first_line(text: str) -> str:
    line = text.strip().splitlines()[0] if text.strip() else "no message recorded"
    return line if len(line) <= _MAX_DETAIL_LENGTH else line[: _MAX_DETAIL_LENGTH - 1] + "…"


# --- recorded runs --------------------------------------------------------------


def load_records(directory: Path, root: Path, scenarios: Sequence[Scenario]) -> list[Record]:
    """Read ``docs/runs/*.json``, oldest first. One bad record stops the report."""
    recorded = {scenario.id: scenario.recorded for scenario in scenarios}
    records = []
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text("utf-8"))
            records.append(_record_from(path.stem, data, root, recorded))
        except (ValueError, OSError) as error:  # ValueError: also broken JSON and bad UTF-8
            raise ReportError(f"{path} is not a valid record: {error}") from error
    return sorted(records, key=lambda record: record.recorded_at)


def _record_from(name: str, data: object, root: Path, recorded: dict[str, bool]) -> Record:
    if not isinstance(data, dict) or set(data) != set(_RECORD_FIELDS):
        raise ValueError(f"it has to be an object with exactly {', '.join(_RECORD_FIELDS)}")
    for field in ("title", "recorded_at", "commit", "command"):
        if not isinstance(data[field], str) or not data[field].strip():
            raise ValueError(f"{field} has to be a non-empty text")
    recorded_at = datetime.fromisoformat(data["recorded_at"])
    if recorded_at.tzinfo is None:
        raise ValueError("recorded_at needs a time zone")

    if not isinstance(data["inputs"], dict) or not data["inputs"]:
        raise ValueError("inputs has to map the files the run depended on to SHA-256 digests")
    changed = []
    for file_name, digest in data["inputs"].items():
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise ValueError(f"the digest of {file_name} is not a SHA-256 digest")
        path = Path(file_name)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError(f"{file_name} is not a path inside the project")
        file = root / path
        if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            changed.append(file_name)

    if not isinstance(data["scenarios"], dict) or not data["scenarios"]:
        raise ValueError("it names no scenario")
    results = {}
    for scenario_id, result in data["scenarios"].items():
        if scenario_id not in recorded:
            raise ValueError(f"{scenario_id} is not in the catalog")
        if not recorded[scenario_id]:
            raise ValueError(f"{scenario_id} is checked by pytest, not by a recorded run")
        if not isinstance(result, dict) or set(result) != {"status", "actual"}:
            raise ValueError(f"{scenario_id} needs exactly status and actual")
        status, actual = result["status"], result["actual"]
        if status not in (PASSED, FAILED, NOT_RUN):
            raise ValueError(f"{scenario_id} has the unknown status {status!r}")
        if not isinstance(actual, str) or not actual.strip():
            raise ValueError(f"{scenario_id} does not say what was observed")
        results[scenario_id] = (status, actual)
    return Record(
        name=name,
        title=data["title"],
        recorded_at=recorded_at,
        commit=data["commit"],
        command=data["command"],
        changed_inputs=tuple(changed),
        scenarios=results,
    )


def judge_records(scenario: Scenario, records: Sequence[Record]) -> tuple[str, str]:
    """Return (status, actual) for a scenario that only recorded runs can show."""
    mine = [record for record in records if scenario.id in record.scenarios]
    if not mine:
        return NOT_RUN, "No recorded run"
    statuses, parts = set(), []
    for record in mine:
        status, actual = record.scenarios[scenario.id]
        origin = f"{_text(record.title)}, {record.recorded_at.date()}"
        if record.changed_inputs:
            status = NOT_RUN
            files = ", ".join(map(_code, record.changed_inputs))
            parts.append(f"{origin}: out of date, changed since: {files}")
        else:
            parts.append(f"{origin}: {status}, {_text(actual)}")
        statuses.add(status)
    for name in scenario.records:
        if name not in {record.name for record in mine}:
            statuses.add(NOT_RUN)
            parts.append(f"no record {_text(name)}")
    if FAILED in statuses:
        together = FAILED
    elif statuses == {PASSED}:
        together = PASSED
    else:
        together = NOT_RUN
    return together, "; ".join(parts)


# --- linking and judging --------------------------------------------------------


def link_outcomes(scenarios: Sequence[Scenario], outcomes: Sequence[Outcome]) -> Links:
    """Group test outcomes by the scenario their name refers to."""
    known = {scenario.id for scenario in scenarios}
    recorded = {scenario.id for scenario in scenarios if scenario.recorded}
    prefixes = sorted({_prefix(sid).lower() for sid in known}, key=len, reverse=True)
    alternatives = "|".join(map(re.escape, prefixes))
    exact = re.compile(rf"test_({alternatives})(\d+)(?=_|\[|$)")
    near_miss = re.compile(rf"test_?({alternatives})[_-]?\d", re.IGNORECASE)

    by_scenario: dict[str, list[Outcome]] = {sid: [] for sid in known}
    outside: list[Outcome] = []
    problems: list[str] = []
    for outcome in outcomes:
        match = exact.match(outcome.name)
        if match:
            scenario_id = f"{match[1].upper()}-{match[2]}"
            if scenario_id in recorded:
                problems.append(
                    f"{outcome.name} is named after {scenario_id}, which only a recorded run "
                    "can show"
                )
            elif scenario_id in known:
                by_scenario[scenario_id].append(outcome)
            else:
                problems.append(f"{outcome.name} points at {scenario_id}, not in the catalog")
        elif near_miss.match(outcome.name):
            problems.append(
                f"{outcome.name} looks like a scenario test but is not named "
                "test_<prefix><number>_..., all in lower case"
            )
        elif outcome.result == "failed":
            outside.append(outcome)
    if problems:
        raise ReportError("test names do not match the catalog: " + "; ".join(problems))
    return Links(by_scenario=by_scenario, failures_outside_scenarios=outside)


def judge(linked: Sequence[Outcome]) -> tuple[str, str]:
    """Return (status, actual) for one scenario; ``actual`` is ready-made Markdown."""
    if not linked:
        return NOT_RUN, "No linked test ran"

    name_counts = Counter(outcome.name for outcome in linked)

    def label(outcome: Outcome) -> str:
        unique = name_counts[outcome.name] == 1
        return _code(outcome.name if unique else f"{outcome.module}::{outcome.name}")

    wording = {
        "failed": "failed",
        "skipped": "skipped",
        "xfailed": "expected failure (xfail)",
    }
    passed = sum(1 for outcome in linked if outcome.result == "passed")
    parts = [f"{passed} of {len(linked)} linked tests passed"]
    for result in ("failed", "skipped", "xfailed"):
        parts += [
            f"{label(outcome)} {wording[result]}: {_text(outcome.detail)}"
            for outcome in linked
            if outcome.result == result
        ]

    results = {outcome.result for outcome in linked}
    if "failed" in results:
        status = FAILED
    elif results == {"passed"}:
        status = PASSED
    else:
        status = NOT_RUN
    return status, "; ".join(parts)


# --- rendering ------------------------------------------------------------------


def render(catalog: Catalog, run: Run, records: Sequence[Record] = ()) -> str:
    links = link_outcomes(catalog.scenarios, run.outcomes)
    judged = {
        scenario.id: judge_records(scenario, records)
        if scenario.recorded
        else judge(links.by_scenario[scenario.id])
        for scenario in catalog.scenarios
    }
    counts = Counter(status for status, _ in judged.values())
    linked_count = sum(len(outcomes) for outcomes in links.by_scenario.values())
    outside = links.failures_outside_scenarios

    lines = [
        "# Test results",
        "",
        "<!-- Generated by scripts/gen_test_results.py from tests/scenarios.toml and a real",
        "     test run. Do not edit by hand; rerun the generator instead. -->",
        "",
        f"**Recorded run:** {run.timestamp}. {run.source}",
        "",
        f"The run has {len(run.outcomes)} test cases; {linked_count} of them are linked to a",
        "scenario through their name (`test_gw01_...` belongs to `GW-01`).",
        "",
        "How to read the status column:",
        "",
        "- **PASS**: at least one test linked to the scenario ran, and every linked test passed.",
        "- **FAIL**: a linked test failed or raised an error.",
        "- **NOT RUN**: no linked test ran, or a linked test was skipped or is an expected",
        "  failure. Nothing is assumed about a test that did not run.",
        "",
        "Scenarios that need a real model, an evaluation run or running containers cannot be",
        "checked by pytest. They take their status only from the recorded runs in docs/runs/;",
        "a record is NOT RUN once a file that its run depended on has changed.",
        "",
        "| Status | Scenarios |",
        "|---|---|",
        f"| {PASSED} | {counts[PASSED]} |",
        f"| {FAILED} | {counts[FAILED]} |",
        f"| {NOT_RUN} | {counts[NOT_RUN]} |",
        "",
        f"{_UNLINKED_HEADING}: {len(outside)}" + (" (listed at the end)" if outside else ""),
        "",
        "To reproduce (runs the whole suite, then rewrites this file):",
        "",
        "```bash",
        "uv run python scripts/gen_test_results.py",
        "```",
    ]

    for key, title in catalog.section_titles.items():
        members = [scenario for scenario in catalog.scenarios if scenario.section == key]
        if not members:
            continue
        lines += [
            "",
            f"## {_text(key)}. {_text(title)}",
            "",
            "| ID | Scenario | Expected | Actual | Status |",
            "|---|---|---|---|---|",
        ]
        for scenario in members:
            status, actual = judged[scenario.id]
            cells = (scenario.id, _text(scenario.title), _text(scenario.expected), actual, status)
            lines.append("| " + " | ".join(cells) + " |")

    if records:
        lines += ["", "## Recorded runs", "", "| Run | Recorded | Commit | Command |"]
        lines += ["|---|---|---|---|"]
        lines += [
            f"| {_text(record.title)} | {record.recorded_at.isoformat()} "
            f"| {_code(record.commit)} | {_code(record.command)} |"
            for record in records
        ]

    if outside:
        lines += ["", f"## {_UNLINKED_HEADING}", "", "| Test | Result |", "|---|---|"]
        lines += [
            f"| {_code(f'{outcome.module}::{outcome.name}')} | failed: {_text(outcome.detail)} |"
            for outcome in outside
        ]
    return "\n".join(lines) + "\n"


def _text(text: str) -> str:
    """Make free text safe to place in the report: one line that is shown as written.

    Characters that would start a table cell, a code span, emphasis, a link or an HTML
    tag are escaped. A bare web address may still be shown as a link.
    """
    safe = " ".join(_CONTROL_CHARACTERS.sub(" ", text).split())
    # The backslash goes first: GitHub reads "\\|" as an escaped backslash and a cell break.
    for char in "\\`|*_[]~":
        safe = safe.replace(char, "\\" + char)
    return safe.replace("&", "&amp;").replace("<", "&lt;")


def _code(text: str) -> str:
    """Show a test name as inline code where that is safe, otherwise as escaped text."""
    if "`" in text or "\\" in text:
        return _text(text)
    return "`" + " ".join(_CONTROL_CHARACTERS.sub(" ", text).split()).replace("|", "\\|") + "`"


# --- command line ---------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root",
        type=Path,
        default=Path("."),
        help="project directory in which the test suite is run (default: current directory)",
    )
    parser.add_argument("--catalog", type=Path, help="default: <root>/tests/scenarios.toml")
    parser.add_argument("--out", type=Path, help="default: <root>/docs/test-results.md")
    parser.add_argument(
        "--junit",
        type=Path,
        help="read this pytest JUnit report instead of running the test suite",
    )
    args = parser.parse_args(argv)
    catalog_path = args.catalog or args.root / "tests" / "scenarios.toml"
    out_path = args.out or args.root / "docs" / "test-results.md"

    try:
        catalog = load_catalog(catalog_path)
        if args.junit is None:
            run = run_suite(args.root)
        else:
            source = (
                f"Read from a supplied JUnit file ({_code(args.junit.name)}). The generator did "
                "not run the tests itself, so it cannot tell whether this file covers the whole "
                "suite or the current code."
            )
            run = read_junit(args.junit, source)
        records = load_records(args.root / "docs" / "runs", args.root, catalog.scenarios)
        _replace_file(out_path, render(catalog, run, records))
    except (ReportError, OSError) as error:
        print(f"gen_test_results: {error}", file=sys.stderr)
        with contextlib.suppress(OSError):
            if out_path.is_file():
                print(
                    f"gen_test_results: {out_path} was left unchanged and may be out of date",
                    file=sys.stderr,
                )
        return 2

    print(f"wrote {out_path}")
    return 0


def _replace_file(path: Path, content: str) -> None:
    """Write the whole file or leave the old one as it was; never a part of the new one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(content, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


# --- pytest plugin ----------------------------------------------------------------
#
# run_suite() starts pytest with "-p gen_test_results", so pytest imports this module
# as a plugin and calls pytest_configure below. The probe writes down what the JUnit
# file does not hold: how many tests were collected, how many ran to the end, how many
# were deselected, and which options narrowed the run.


class _RunProbe:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.deselected = 0
        self.finished: set[str] = set()

    def pytest_deselected(self, items: Sequence[object]) -> None:
        self.deselected += len(items)

    def pytest_runtest_logreport(self, report) -> None:
        # A test ran to the end when its call phase was reported, or when its setup did
        # not pass (failed or skipped), because then there is no call phase.
        if report.when == "call" or (report.when == "setup" and not report.passed):
            self.finished.add(report.nodeid)

    def pytest_sessionfinish(self, session) -> None:
        config = session.config
        facts = {
            "collected": session.testscollected,
            "finished": len(self.finished),
            "deselected": self.deselected,
            "narrowing_options": [
                spelling
                for name, spelling in _NARROWING_OPTIONS
                if getattr(config.option, name, None)
            ],
            # The generator passes no paths itself, so these can only come from addopts.
            "paths_in_options": config.args_source is config.ArgsSource.ARGS,
        }
        self.path.write_text(json.dumps(facts), encoding="utf-8")


def pytest_configure(config) -> None:
    target = os.environ.get(_PROBE_ENVIRONMENT_VARIABLE)
    if target:
        config.pluginmanager.register(_RunProbe(Path(target)), "gen-test-results-probe")


if __name__ == "__main__":
    sys.exit(main())
