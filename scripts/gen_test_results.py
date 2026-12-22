"""Generate docs/test-results.md from the scenario catalog and a pytest JUnit report.

Usage, from the repository root::

    uv run pytest --junitxml=.test-results/junit.xml
    uv run python scripts/gen_test_results.py

A test is linked to a scenario through its name: ``test_gw01_...`` belongs to
``GW-01``. A scenario is reported as PASS only if at least one linked test ran
and every linked test passed. Nothing is assumed about a test that did not run.
"""

import argparse
import re
import sys
import tomllib
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

PASSED = "PASS"
FAILED = "FAIL"
NOT_RUN = "NOT RUN"

_SCENARIO_ID = re.compile(r"[A-Z][A-Z0-9]*-\d{2}")
_MAX_DETAIL_LENGTH = 200


class ReportError(Exception):
    """The catalog or the test run cannot be turned into a truthful report."""


@dataclass(frozen=True)
class Scenario:
    id: str
    section: str
    title: str
    expected: str


@dataclass(frozen=True)
class Outcome:
    """What happened to one test in the recorded run."""

    name: str
    result: str  # "passed", "failed" or "skipped"
    detail: str


@dataclass(frozen=True)
class Run:
    timestamp: str
    outcomes: list[Outcome]


@dataclass(frozen=True)
class Catalog:
    section_titles: dict[str, str]
    scenarios: list[Scenario]


def load_catalog(path: Path) -> Catalog:
    with path.open("rb") as handle:
        data = tomllib.load(handle)

    scenarios: list[Scenario] = []
    seen: set[str] = set()
    for entry in data.get("scenario", []):
        try:
            scenario = Scenario(
                id=entry["id"],
                section=entry["section"],
                title=entry["title"],
                expected=entry["expected"],
            )
        except KeyError as missing:
            raise ReportError(f"catalog entry {entry!r} has no {missing} field") from missing
        if not _SCENARIO_ID.fullmatch(scenario.id):
            raise ReportError(f"scenario id {scenario.id!r} does not look like 'GW-01'")
        if scenario.id in seen:
            raise ReportError(f"scenario id {scenario.id} appears more than once in the catalog")
        seen.add(scenario.id)
        scenarios.append(scenario)
    return Catalog(section_titles=dict(data.get("sections", {})), scenarios=scenarios)


def read_run(path: Path) -> Run | None:
    """Read a pytest JUnit report; ``None`` means no run has been recorded."""
    if not path.exists():
        return None
    # The report is written locally by pytest, not received from outside.
    root = ET.parse(path).getroot()  # noqa: S314
    suite = root if root.tag == "testsuite" else root.find("testsuite")
    timestamp = suite.get("timestamp", "unknown time") if suite is not None else "unknown time"

    outcomes: list[Outcome] = []
    for case in root.iter("testcase"):
        name = case.get("name", "")
        problem = case.find("failure")
        if problem is None:
            problem = case.find("error")
        skip = case.find("skipped")
        if problem is not None:
            outcomes.append(Outcome(name, "failed", _first_line(problem.get("message", ""))))
        elif skip is not None:
            outcomes.append(Outcome(name, "skipped", _first_line(skip.get("message", ""))))
        else:
            outcomes.append(Outcome(name, "passed", ""))
    return Run(timestamp=timestamp, outcomes=outcomes)


def link_outcomes(scenarios: Sequence[Scenario], outcomes: Sequence[Outcome]) -> dict[str, list]:
    """Group test outcomes by the scenario their name refers to."""
    known = {scenario.id for scenario in scenarios}
    prefixes = sorted({sid.split("-")[0].lower() for sid in known}, key=len, reverse=True)
    linked: dict[str, list[Outcome]] = {sid: [] for sid in known}
    if not prefixes:
        return linked
    pattern = re.compile(rf"test_({'|'.join(map(re.escape, prefixes))})(\d+)(?=_|\[|$)")

    unknown: list[str] = []
    for outcome in outcomes:
        match = pattern.match(outcome.name)
        if match is None:
            continue
        scenario_id = f"{match[1].upper()}-{match[2]}"
        if scenario_id in known:
            linked[scenario_id].append(outcome)
        else:
            unknown.append(f"{scenario_id} (from {outcome.name})")
    if unknown:
        raise ReportError(
            "tests are named after scenario IDs that are not in the catalog: " + ", ".join(unknown)
        )
    return linked


def judge(linked: Sequence[Outcome]) -> tuple[str, str]:
    """Return (status, actual) for one scenario from its linked test outcomes."""
    if not linked:
        return NOT_RUN, "No linked test ran"

    passed = sum(1 for outcome in linked if outcome.result == "passed")
    failures = [outcome for outcome in linked if outcome.result == "failed"]
    skips = [outcome for outcome in linked if outcome.result == "skipped"]
    parts = [f"{passed} of {len(linked)} linked tests passed"]
    parts += [f"`{outcome.name}` failed: {outcome.detail}" for outcome in failures]
    parts += [f"`{outcome.name}` skipped: {outcome.detail}" for outcome in skips]

    if failures:
        status = FAILED
    elif skips:
        status = NOT_RUN
    else:
        status = PASSED
    return status, "; ".join(parts)


def render(catalog: Catalog, run: Run | None, junit_path: Path) -> str:
    linked = link_outcomes(catalog.scenarios, run.outcomes if run else [])
    judged = {scenario.id: judge(linked[scenario.id]) for scenario in catalog.scenarios}
    counts = Counter(status for status, _ in judged.values())

    if run is None:
        recorded = (
            "**Recorded run:** none. No test run has been recorded, so every scenario is NOT RUN."
        )
    else:
        recorded = (
            f"**Recorded run:** {run.timestamp}, {len(run.outcomes)} test cases "
            f"in the pytest report (`{junit_path.as_posix()}`)."
        )

    lines = [
        "# Test results",
        "",
        "<!-- Generated by scripts/gen_test_results.py from tests/scenarios.toml and a",
        "     pytest JUnit report. Do not edit by hand; rerun the generator instead. -->",
        "",
        recorded,
        "",
        "How to read the status column:",
        "",
        "- **PASS**: at least one test linked to the scenario ran, and every linked test passed.",
        "- **FAIL**: a linked test failed or raised an error.",
        "- **NOT RUN**: no linked test ran, or a linked test was skipped. Nothing is assumed",
        "  about a test that did not run.",
        "",
        "A test is linked to a scenario through its name (`test_gw01_...` belongs to `GW-01`).",
        "",
        "| Status | Scenarios |",
        "|---|---|",
        f"| {PASSED} | {counts[PASSED]} |",
        f"| {FAILED} | {counts[FAILED]} |",
        f"| {NOT_RUN} | {counts[NOT_RUN]} |",
        "",
        "To reproduce:",
        "",
        "```bash",
        "uv run pytest --junitxml=.test-results/junit.xml",
        "uv run python scripts/gen_test_results.py",
        "```",
    ]

    current_section = None
    for scenario in catalog.scenarios:
        if scenario.section != current_section:
            current_section = scenario.section
            title = catalog.section_titles.get(scenario.section)
            heading = f"{scenario.section}. {title}" if title else scenario.section
            lines += [
                "",
                f"## {heading}",
                "",
                "| ID | Scenario | Expected | Actual | Status |",
                "|---|---|---|---|---|",
            ]
        status, actual = judged[scenario.id]
        cells = (scenario.id, scenario.title, scenario.expected, actual, status)
        lines.append("| " + " | ".join(_cell(cell) for cell in cells) + " |")
    return "\n".join(lines) + "\n"


def _first_line(text: str) -> str:
    line = text.strip().splitlines()[0] if text.strip() else "no message recorded"
    return line if len(line) <= _MAX_DETAIL_LENGTH else line[: _MAX_DETAIL_LENGTH - 1] + "…"


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", r"\|")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--catalog", type=Path, default=Path("tests/scenarios.toml"))
    parser.add_argument("--junit", type=Path, default=Path(".test-results/junit.xml"))
    parser.add_argument("--out", type=Path, default=Path("docs/test-results.md"))
    args = parser.parse_args(argv)

    try:
        catalog = load_catalog(args.catalog)
        document = render(catalog, read_run(args.junit), args.junit)
    except ReportError as error:
        print(f"gen_test_results: {error}", file=sys.stderr)
        return 2

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(document, encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
