"""Behaviour of ``scripts/gen_test_results.py``, which writes ``docs/test-results.md``.

The report must never show a scenario as passed unless every test linked to it
really ran and passed. Tests are linked to scenarios by name: ``test_gw01_...``
belongs to scenario ``GW-01``.

The JUnit fixtures below mirror what pytest 9 writes with ``--junitxml``.
"""

import re
from pathlib import Path
from textwrap import dedent

import pytest

import gen_test_results

CATALOG = dedent(
    """
    [sections]
    A = "Gateway"

    [[scenario]]
    id = "GW-01"
    section = "A"
    title = "Valid request"
    expected = "Returns the model answer"

    [[scenario]]
    id = "GW-02"
    section = "A"
    title = "Invalid credentials"
    expected = "HTTP 401 | no model call"
    """
)

RUN_TIMESTAMP = "2026-12-22T21:09:03.598489+03:00"


def passed(name: str) -> str:
    return f'<testcase classname="tests.gateway.test_gateway" name="{name}" time="0.001" />'


def failed(name: str, message: str) -> str:
    return (
        f'<testcase classname="tests.gateway.test_gateway" name="{name}" time="0.001">'
        f'<failure message="{message}">traceback text</failure></testcase>'
    )


def errored(name: str, message: str) -> str:
    return (
        f'<testcase classname="tests.gateway.test_gateway" name="{name}" time="0.001">'
        f'<error message="{message}">traceback text</error></testcase>'
    )


def skipped(name: str, reason: str, kind: str = "pytest.skip") -> str:
    return (
        f'<testcase classname="tests.gateway.test_gateway" name="{name}" time="0.000">'
        f'<skipped type="{kind}" message="{reason}">location: {reason}</skipped></testcase>'
    )


def junit_report(*testcases: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<testsuites name="pytest tests">'
        f'<testsuite name="pytest" errors="0" failures="0" skipped="0" tests="{len(testcases)}"'
        f' time="0.022" timestamp="{RUN_TIMESTAMP}" hostname="host">'
        + "".join(testcases)
        + "</testsuite></testsuites>"
    )


class Report:
    """The generated document, read back the way a reader of the table would."""

    def __init__(self, exit_code: int, path: Path) -> None:
        self.exit_code = exit_code
        self.path = path
        self.text = path.read_text(encoding="utf-8") if path.exists() else ""

    def row(self, scenario_id: str) -> dict[str, str]:
        for line in self.text.splitlines():
            cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line)[1:-1]]
            if cells and cells[0] == scenario_id:
                assert len(cells) == 5, f"row for {scenario_id} has {len(cells)} cells: {line}"
                return dict(
                    zip(("id", "scenario", "expected", "actual", "status"), cells, strict=True)
                )
        raise AssertionError(f"no row for {scenario_id} in:\n{self.text}")

    def status(self, scenario_id: str) -> str:
        return self.row(scenario_id)["status"]


def generate(tmp_path: Path, junit_xml: str | None, catalog: str = CATALOG) -> Report:
    catalog_path = tmp_path / "scenarios.toml"
    catalog_path.write_text(catalog, encoding="utf-8")
    junit_path = tmp_path / "junit.xml"
    if junit_xml is not None:
        junit_path.write_text(junit_xml, encoding="utf-8")
    out_path = tmp_path / "test-results.md"
    exit_code = gen_test_results.main(
        ["--catalog", str(catalog_path), "--junit", str(junit_path), "--out", str(out_path)]
    )
    return Report(exit_code, out_path)


def test_tr01_scenario_without_a_linked_test_is_not_run(tmp_path: Path) -> None:
    report = generate(tmp_path, junit_report(passed("test_gw01_returns_answer")))

    assert report.exit_code == 0
    assert report.status("GW-02") == "NOT RUN"


def test_tr02_scenario_passes_when_every_linked_test_passed(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(
            passed("test_gw01_returns_answer"),
            passed("test_gw01_records_usage[haiku]"),
        ),
    )

    assert report.status("GW-01") == "PASS"
    assert report.row("GW-01")["actual"].startswith("2 of 2 ")


@pytest.mark.parametrize("broken", [failed, errored])
def test_tr03_failed_or_errored_linked_test_fails_the_scenario(tmp_path: Path, broken) -> None:
    report = generate(
        tmp_path,
        junit_report(
            passed("test_gw01_returns_answer"),
            broken("test_gw01_records_usage", "AssertionError: cost is None&#10;assert None"),
        ),
    )

    row = report.row("GW-01")
    assert row["status"] == "FAIL"
    assert "test_gw01_records_usage" in row["actual"]
    assert "AssertionError: cost is None" in row["actual"]


@pytest.mark.parametrize("kind", ["pytest.skip", "pytest.xfail"])
@pytest.mark.parametrize("with_passing_sibling", [True, False])
def test_tr04_skipped_linked_test_is_never_a_pass(
    tmp_path: Path, kind: str, with_passing_sibling: bool
) -> None:
    testcases = [skipped("test_gw01_real_call", "needs a real key", kind)]
    if with_passing_sibling:
        testcases.append(passed("test_gw01_returns_answer"))

    report = generate(tmp_path, junit_report(*testcases))

    row = report.row("GW-01")
    assert row["status"] == "NOT RUN"
    assert "needs a real key" in row["actual"]


@pytest.mark.parametrize(
    ("test_name", "unknown_id"),
    [("test_gw99_typo_in_the_id", "GW-99"), ("test_gw1_digit_missing", "GW-1")],
)
def test_tr05_test_named_after_an_unknown_scenario_is_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], test_name: str, unknown_id: str
) -> None:
    report = generate(tmp_path, junit_report(passed(test_name)))

    assert report.exit_code != 0
    assert not report.path.exists()
    assert unknown_id in capsys.readouterr().err


def test_tr05_tests_outside_the_naming_convention_are_ignored(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(
            passed("test_installed_version_matches_package_version"),
            passed("test_sha256_digest_is_stable"),
            passed("test_gw01_returns_answer"),
        ),
    )

    assert report.exit_code == 0
    assert report.status("GW-01") == "PASS"
    assert report.row("GW-01")["actual"].startswith("1 of 1 ")


def test_tr06_without_a_recorded_run_every_scenario_is_not_run(tmp_path: Path) -> None:
    report = generate(tmp_path, junit_xml=None)

    assert report.exit_code == 0
    assert report.status("GW-01") == "NOT RUN"
    assert report.status("GW-02") == "NOT RUN"


def test_tr07_report_states_when_the_recorded_run_happened(tmp_path: Path) -> None:
    report = generate(tmp_path, junit_report(passed("test_gw01_returns_answer")))

    assert "2026-12-22T21:09:03" in report.text


def test_tr08_pipe_characters_do_not_break_the_table(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(failed("test_gw02_rejects_bad_token", "assert 200 == 401 | wrong branch")),
    )

    row = report.row("GW-02")
    assert row["expected"] == r"HTTP 401 \| no model call"
    assert r"assert 200 == 401 \| wrong branch" in row["actual"]


def test_tr09_duplicate_scenario_ids_are_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    duplicated = CATALOG + dedent(
        """
        [[scenario]]
        id = "GW-01"
        section = "A"
        title = "Same ID again"
        expected = "Anything"
        """
    )

    report = generate(tmp_path, junit_xml=None, catalog=duplicated)

    assert report.exit_code != 0
    assert not report.path.exists()
    assert "GW-01" in capsys.readouterr().err
