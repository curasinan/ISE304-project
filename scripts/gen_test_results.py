"""Generate docs/test-results.md from the scenario catalog and a real test run.

Usage, from the repository root::

    uv run python scripts/gen_test_results.py

The generator runs the whole test suite itself and then writes the report, so
the report describes a complete run of the code as it is now. With
``--junit FILE`` it reads an existing pytest JUnit report instead; the report
then says that the generator could not check what that file covers.

A test is linked to a scenario through its name: ``test_gw01_...`` belongs to
``GW-01``. A scenario is PASS only if at least one linked test ran and every
linked test passed. A failed test is never dropped: one that belongs to no
scenario is listed at the end of the report. A run that is known to be
incomplete (collection error, module skipped at collection, deselected tests)
is refused.

Exit status: 0 when the report was written, even if it contains failures;
2 when no truthful report could be written. In that case nothing is written.
"""

import argparse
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
from pathlib import Path

PASSED = "PASS"
FAILED = "FAIL"
NOT_RUN = "NOT RUN"

_SCENARIO_ID = re.compile(r"[A-Z][A-Z0-9]*-\d{2}")
_SCENARIO_FIELDS = ("id", "section", "title", "expected")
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


class ReportError(Exception):
    """The catalog or the test run cannot be turned into a truthful report."""


@dataclass(frozen=True)
class Scenario:
    id: str
    section: str
    title: str
    expected: str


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

    unknown = sorted(set(data) - {"sections", "scenario"})
    if unknown:
        raise ReportError(f"{path} has unknown top-level entries: {', '.join(unknown)}")
    sections = data.get("sections", {})
    if not isinstance(sections, dict) or not all(isinstance(t, str) for t in sections.values()):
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
    for field in _SCENARIO_FIELDS:
        value = entry.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ReportError(f"catalog entry {entry!r} needs a non-empty text field {field!r}")
    return Scenario(**{field: entry[field] for field in _SCENARIO_FIELDS})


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
    """Run the whole suite under ``root`` with pytest and read its results."""
    # A selection left in the shell must not shorten the run.
    environment = {name: value for name, value in os.environ.items() if name != "PYTEST_ADDOPTS"}
    with tempfile.TemporaryDirectory() as scratch:
        junit_path = Path(scratch) / "junit.xml"
        # --maxfail=0 overrides a "stop on first failure" setting in the project configuration.
        command = [sys.executable, "-m", "pytest", f"--junitxml={junit_path}", "--maxfail=0"]
        completed = subprocess.run(  # noqa: S603 - fixed command, no shell
            command, cwd=root, env=environment, capture_output=True, text=True, check=False
        )
        output_lines = [line for line in completed.stdout.splitlines() if line.strip()]
        if completed.returncode not in (0, 1):
            meaning = _PYTEST_EXIT_CODES.get(completed.returncode, "unexpected exit code")
            tail = "\n".join(output_lines[-15:] + completed.stderr.splitlines()[-15:])
            raise ReportError(
                f"pytest ended with exit code {completed.returncode} ({meaning}), "
                f"so there is no complete run to report. Its last output:\n{tail}"
            )
        deselected = re.search(r"(\d+) deselected", output_lines[-1] if output_lines else "")
        if deselected:
            raise ReportError(
                f"{deselected[1]} tests were deselected, so the run is incomplete. Remove the "
                "selection (-k, -m, --deselect, --lf) from the pytest configuration and mark "
                "single tests with skip instead."
            )
        source = (
            "The generator ran the full test suite itself "
            f"(`python -m pytest`, exit code {completed.returncode})."
        )
        return read_junit(junit_path, source)


def read_junit(path: Path, source: str) -> Run:
    """Read a pytest JUnit report. Refuses a report of a run that skipped whole modules."""
    try:
        # The file is written by pytest on this machine, not received from outside.
        root = ET.parse(path).getroot()  # noqa: S314
    except ET.ParseError as error:
        raise ReportError(f"{path.name} is not a readable JUnit report: {error}") from error
    if root.tag not in ("testsuites", "testsuite"):
        raise ReportError(f"{path.name} is not a pytest JUnit report (root element <{root.tag}>)")
    suite = root if root.tag == "testsuite" else root.find("testsuite")
    timestamp = suite.get("timestamp", "unknown time") if suite is not None else "unknown time"

    merged: dict[tuple[str, str], Outcome] = {}
    not_collected: list[str] = []
    for case in root.iter("testcase"):
        outcome = _outcome_from(case)
        if not outcome.module or outcome.detail in _COLLECTION_MESSAGES:
            not_collected.append(f"{outcome.name} ({outcome.detail})")
            continue
        key = (outcome.module, outcome.name)
        merged[key] = _worse(merged[key], outcome) if key in merged else outcome
    if not_collected:
        raise ReportError(
            "the run is incomplete, the tests in these modules did not run: "
            + ", ".join(not_collected)
            + ". Fix the module, or skip single tests instead of the whole module."
        )
    return Run(timestamp=timestamp, source=source, outcomes=list(merged.values()))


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


# --- linking and judging --------------------------------------------------------


def link_outcomes(scenarios: Sequence[Scenario], outcomes: Sequence[Outcome]) -> Links:
    """Group test outcomes by the scenario their name refers to."""
    known = {scenario.id for scenario in scenarios}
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
            if scenario_id in known:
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


def render(catalog: Catalog, run: Run) -> str:
    links = link_outcomes(catalog.scenarios, run.outcomes)
    judged = {scenario.id: judge(links.by_scenario[scenario.id]) for scenario in catalog.scenarios}
    counts = Counter(status for status, _ in judged.values())
    linked_count = sum(len(outcomes) for outcomes in links.by_scenario.values())
    outside = links.failures_outside_scenarios

    lines = [
        "# Test results",
        "",
        "<!-- Generated by scripts/gen_test_results.py from tests/scenarios.toml and a real",
        "     test run. Do not edit by hand; rerun the generator instead. -->",
        "",
        f"**Recorded run:** {_text(run.timestamp)}. {run.source}",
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

    if outside:
        lines += ["", f"## {_UNLINKED_HEADING}", "", "| Test | Result |", "|---|---|"]
        lines += [
            f"| {_code(f'{outcome.module}::{outcome.name}')} | failed: {_text(outcome.detail)} |"
            for outcome in outside
        ]
    return "\n".join(lines) + "\n"


def _text(text: str) -> str:
    """Make free text safe inside a table cell: one line, no markup, no cell breaks."""
    safe = " ".join(text.split())
    # The backslash goes first: GitHub reads "\\|" as an escaped backslash and a cell break.
    for char, escaped in (
        ("\\", "\\\\"),
        ("`", "\\`"),
        ("|", "\\|"),
        ("&", "&amp;"),
        ("<", "&lt;"),
    ):
        safe = safe.replace(char, escaped)
    return safe


def _code(text: str) -> str:
    """Show a test name as inline code where that is safe, otherwise as escaped text."""
    if "`" in text or "\\" in text:
        return _text(text)
    return "`" + " ".join(text.split()).replace("|", "\\|") + "`"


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
        document = render(catalog, run)
    except (ReportError, OSError) as error:
        print(f"gen_test_results: {error}", file=sys.stderr)
        if out_path.exists():
            print(
                f"gen_test_results: {out_path} was left unchanged and may be out of date",
                file=sys.stderr,
            )
        return 2

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(document, encoding="utf-8")
    print(f"wrote {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
