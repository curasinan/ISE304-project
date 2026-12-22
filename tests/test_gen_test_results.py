"""Behaviour of ``scripts/gen_test_results.py``, which writes ``docs/test-results.md``.

The report must never show a scenario as passed unless every test linked to it
really ran and passed, and it must never lose a failure. Tests are linked to
scenarios by name: ``test_gw01_...`` belongs to scenario ``GW-01``.

Two kinds of fixtures are used. Hand-written JUnit files mirror what pytest 9
writes with ``--junitxml`` and are passed with ``--junit``. Small throw-away
projects are run by the generator itself, with the real pytest, to cover what
only a real run produces (collection errors, deselected tests).
"""

from pathlib import Path
from textwrap import dedent
from xml.sax.saxutils import quoteattr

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
MODULE = "tests.gateway.test_gateway"


def junit_case(name: str, inner: str = "", module: str = MODULE) -> str:
    return f'<testcase classname="{module}" name={quoteattr(name)} time="0.001">{inner}</testcase>'


def passed(name: str, module: str = MODULE) -> str:
    return junit_case(name, module=module)


def failed(name: str, message: str, module: str = MODULE) -> str:
    return junit_case(name, f"<failure message={quoteattr(message)}>traceback</failure>", module)


def errored(name: str, message: str, module: str = MODULE) -> str:
    return junit_case(name, f"<error message={quoteattr(message)}>traceback</error>", module)


def skipped(name: str, reason: str, kind: str = "pytest.skip") -> str:
    return junit_case(
        name, f"<skipped type={quoteattr(kind)} message={quoteattr(reason)}>location</skipped>"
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


def split_row(line: str) -> list[str]:
    """Split a table row the way GitHub does: a backslash escapes the next character."""
    cells: list[str] = []
    current: list[str] = []
    position = 0
    while position < len(line):
        char = line[position]
        if char == "\\" and position + 1 < len(line):
            current.append(line[position : position + 2])
            position += 2
            continue
        if char == "|":
            cells.append("".join(current).strip())
            current = []
        else:
            current.append(char)
        position += 1
    cells.append("".join(current).strip())
    return cells[1:-1]


class Report:
    """The generated document, read back the way a reader of the tables would."""

    def __init__(self, exit_code: int, path: Path) -> None:
        self.exit_code = exit_code
        self.path = path
        self.text = path.read_text(encoding="utf-8") if path.exists() else ""

    def rows(self) -> list[list[str]]:
        return [split_row(line) for line in self.text.splitlines() if line.startswith("|")]

    def row(self, scenario_id: str) -> dict[str, str]:
        for cells in self.rows():
            if cells and cells[0] == scenario_id:
                assert len(cells) == 5, f"row for {scenario_id} has {len(cells)} cells: {cells}"
                return dict(
                    zip(("id", "scenario", "expected", "actual", "status"), cells, strict=True)
                )
        raise AssertionError(f"no row for {scenario_id} in:\n{self.text}")

    def status(self, scenario_id: str) -> str:
        return self.row(scenario_id)["status"]

    def summary(self) -> dict[str, int]:
        return {
            cells[0]: int(cells[1])
            for cells in self.rows()
            if len(cells) == 2 and cells[0] in ("PASS", "FAIL", "NOT RUN")
        }

    def failures_outside_scenarios(self) -> list[list[str]]:
        heading = "## Failed tests that belong to no scenario"
        if heading not in self.text:
            return []
        table = self.text.split(heading, 1)[1]
        rows = [split_row(line) for line in table.splitlines() if line.startswith("|")]
        return rows[2:]  # without the header row and the separator row


def generate(tmp_path: Path, junit_xml: str | None, catalog: str | None = CATALOG) -> Report:
    """Build a report from a supplied JUnit file."""
    catalog_path = tmp_path / "scenarios.toml"
    if catalog is not None:
        catalog_path.write_text(catalog, encoding="utf-8")
    junit_path = tmp_path / "junit.xml"
    if junit_xml is not None:
        junit_path.write_text(junit_xml, encoding="utf-8")
    out_path = tmp_path / "test-results.md"
    exit_code = gen_test_results.main(
        ["--catalog", str(catalog_path), "--junit", str(junit_path), "--out", str(out_path)]
    )
    return Report(exit_code, out_path)


def run_suite(tmp_path: Path, files: dict[str, str], catalog: str = CATALOG) -> Report:
    """Let the generator run a throw-away project with the real pytest."""
    project = tmp_path / "project"
    for relative_path, content in files.items():
        target = project / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(dedent(content), encoding="utf-8")
    (project / "tests" / "scenarios.toml").write_text(catalog, encoding="utf-8")
    exit_code = gen_test_results.main(["--root", str(project)])
    return Report(exit_code, project / "docs" / "test-results.md")


# --- TR-01 .. TR-04: how a scenario gets its status ---------------------------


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
            broken("test_gw01_records_usage", "AssertionError: cost is None\nassert None"),
        ),
    )

    row = report.row("GW-01")
    assert row["status"] == "FAIL"
    assert "test_gw01_records_usage" in row["actual"]
    assert "AssertionError: cost is None" in row["actual"]


def test_tr03_parametrized_and_bare_test_names_are_linked(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(failed("test_gw01[haiku]", "boom"), failed("test_gw02", "boom")),
    )

    assert report.status("GW-01") == "FAIL"
    assert report.status("GW-02") == "FAIL"


def test_tr03_a_failure_outweighs_a_skip(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(
            skipped("test_gw01_real_call", "needs a real key"),
            failed("test_gw01_records_usage", "boom"),
        ),
    )

    assert report.status("GW-01") == "FAIL"


def test_tr03_same_test_name_in_two_modules_counts_as_two_tests(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(
            failed("test_gw01_returns_answer", "boom", module="tests.gateway.test_a"),
            passed("test_gw01_returns_answer", module="tests.assistant.test_b"),
        ),
    )

    row = report.row("GW-01")
    assert row["status"] == "FAIL"
    assert row["actual"].startswith("1 of 2 ")
    assert "tests.gateway.test_a" in row["actual"]


@pytest.mark.parametrize(
    ("kind", "wording"),
    [("pytest.skip", "skipped"), ("pytest.xfail", "expected failure")],
)
@pytest.mark.parametrize("with_passing_sibling", [True, False])
def test_tr04_skipped_linked_test_is_never_a_pass(
    tmp_path: Path, kind: str, wording: str, with_passing_sibling: bool
) -> None:
    testcases = [skipped("test_gw01_real_call", "needs a real key", kind)]
    if with_passing_sibling:
        testcases.append(passed("test_gw01_returns_answer"))

    report = generate(tmp_path, junit_report(*testcases))

    row = report.row("GW-01")
    assert row["status"] == "NOT RUN"
    assert wording in row["actual"]
    assert "needs a real key" in row["actual"]


# --- TR-05: test names that point at no scenario ------------------------------


@pytest.mark.parametrize(
    ("test_name", "unknown_id"),
    [
        ("test_gw99_typo_in_the_id", "GW-99"),
        ("test_gw1_digit_missing", "GW-1"),
        ("test_gw011_digit_too_many", "GW-011"),
    ],
)
def test_tr05_test_named_after_an_unknown_scenario_is_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], test_name: str, unknown_id: str
) -> None:
    report = generate(tmp_path, junit_report(passed(test_name)))

    assert report.exit_code == 2
    assert not report.path.exists()
    assert unknown_id in capsys.readouterr().err


@pytest.mark.parametrize(
    "test_name",
    [
        "test_GW02_upper_case",
        "test_gw_02_extra_underscore",
        "test_gw02a_letter_after_the_number",
        "testgw02_missing_underscore",
    ],
)
def test_tr05_test_name_that_nearly_matches_a_scenario_is_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], test_name: str
) -> None:
    report = generate(
        tmp_path, junit_report(passed("test_gw02_rejects_bad_token"), passed(test_name))
    )

    assert report.exit_code == 2
    assert not report.path.exists()
    assert test_name in capsys.readouterr().err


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


# --- TR-06: the generator runs the suite itself -------------------------------


def test_tr06_generator_runs_the_suite_itself_by_default(tmp_path: Path) -> None:
    report = run_suite(
        tmp_path,
        {
            "tests/test_gateway.py": """
                def test_gw01_returns_answer():
                    assert True


                def test_gw02_rejects_bad_token():
                    status = 200
                    assert status == 401
            """,
        },
    )

    assert report.exit_code == 0
    assert report.status("GW-01") == "PASS"
    assert report.status("GW-02") == "FAIL"
    assert "assert 200 == 401" in report.row("GW-02")["actual"]
    assert "ran the full test suite itself" in report.text


def test_tr06_stop_on_first_failure_setting_does_not_shorten_the_run(tmp_path: Path) -> None:
    report = run_suite(
        tmp_path,
        {
            "pytest.ini": """
                [pytest]
                addopts = -x
            """,
            "tests/test_a.py": """
                def test_gw01_returns_answer():
                    raise AssertionError("first failure")
            """,
            "tests/test_b.py": """
                def test_gw02_rejects_bad_token():
                    raise AssertionError("second failure")
            """,
        },
    )

    assert report.exit_code == 0
    assert report.status("GW-01") == "FAIL"
    assert report.status("GW-02") == "FAIL"


def test_tr06_test_selection_left_in_the_shell_does_not_shorten_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k returns_answer")

    report = run_suite(
        tmp_path,
        {
            "tests/test_gateway.py": """
                def test_gw01_returns_answer():
                    assert True


                def test_gw02_rejects_bad_token():
                    raise AssertionError("must still be run")
            """,
        },
    )

    assert report.exit_code == 0
    assert report.status("GW-02") == "FAIL"


# --- TR-07: what the report says about its source -----------------------------


def test_tr07_report_states_when_the_recorded_run_happened(tmp_path: Path) -> None:
    report = generate(tmp_path, junit_report(passed("test_gw01_returns_answer")))

    assert "2026-12-22T21:09:03" in report.text


def test_tr07_report_says_when_it_was_built_from_a_supplied_file(tmp_path: Path) -> None:
    report = generate(tmp_path, junit_report(passed("test_gw01_returns_answer")))

    assert "junit.xml" in report.text
    assert "ran the full test suite itself" not in report.text
    assert str(tmp_path) not in report.text


# --- TR-08: text from tests and catalog cannot break or spoof the table --------


def test_tr08_pipe_characters_do_not_break_the_table(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(failed("test_gw02_rejects_bad_token", "assert 200 == 401 | wrong branch")),
    )

    row = report.row("GW-02")
    assert row["expected"] == r"HTTP 401 \| no model call"
    assert r"assert 200 == 401 \| wrong branch" in row["actual"]
    assert row["status"] == "FAIL"


def test_tr08_backslash_before_a_pipe_does_not_shift_the_columns(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(failed("test_gw02_rejects_bad_token", r"row was 'a \| PASS | b'")),
    )

    assert report.status("GW-02") == "FAIL"


def test_tr08_html_in_a_failure_message_is_not_rendered(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(
            failed("test_gw02_rejects_bad_token", "got </td><td>PASS</td><td> in body"),
        ),
    )

    assert report.status("GW-02") == "FAIL"
    assert "<td>" not in report.text
    assert "</td>" not in report.text


@pytest.mark.parametrize(
    ("message", "shown_as"),
    [
        ("expected `x` here", r"expected \`x\` here"),
        ("saw the &lt;b&gt; entity", "saw the &amp;lt;b&amp;gt; entity"),
    ],
)
def test_tr08_markup_characters_in_a_message_are_shown_literally(
    tmp_path: Path, message: str, shown_as: str
) -> None:
    report = generate(tmp_path, junit_report(failed("test_gw02_rejects_bad_token", message)))

    assert shown_as in report.row("GW-02")["actual"]


def test_tr08_long_failure_message_is_shortened(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(failed("test_gw02_rejects_bad_token", "response body was " + "x" * 2000)),
    )

    row = report.row("GW-02")
    assert "response body was xxx" in row["actual"]
    assert len(row["actual"]) < 400


@pytest.mark.parametrize("test_name", ["test_gw02[a|b]", "test_gw02[a`b|c]", "test_gw02[a\\|b]"])
def test_tr08_special_characters_in_a_test_name_keep_the_row_intact(
    tmp_path: Path, test_name: str
) -> None:
    report = generate(tmp_path, junit_report(failed(test_name, "boom")))

    assert report.status("GW-02") == "FAIL"


def test_tr08_pipe_in_a_scenario_title_keeps_the_row_intact(tmp_path: Path) -> None:
    catalog = CATALOG.replace('title = "Valid request"', 'title = "a | PASS | b"')

    report = generate(tmp_path, junit_report(failed("test_gw01_returns_answer", "boom")), catalog)

    row = report.row("GW-01")
    assert row["scenario"] == r"a \| PASS \| b"
    assert row["status"] == "FAIL"


# --- TR-09: the catalog itself is checked --------------------------------------


def scenario(scenario_id: str, section: str = "A", title: str = '"Some title"') -> str:
    return dedent(
        f"""
        [[scenario]]
        id = "{scenario_id}"
        section = "{section}"
        title = {title}
        expected = "Anything"
        """
    )


def test_tr09_duplicate_scenario_ids_are_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = generate(tmp_path, junit_report(), catalog=CATALOG + scenario("GW-01"))

    assert report.exit_code == 2
    assert not report.path.exists()
    assert "GW-01" in capsys.readouterr().err


@pytest.mark.parametrize(
    "catalog",
    [
        pytest.param(CATALOG.replace("[[scenario]]", "[[scenarios]]"), id="misspelt-table"),
        pytest.param('[sections]\nA = "Gateway"\n', id="no-scenarios"),
        pytest.param(CATALOG + scenario("GW-03", section="Z"), id="unknown-section"),
        pytest.param(CATALOG + scenario("GW1-01"), id="prefix-is-another-prefix-plus-digit"),
        pytest.param(CATALOG + scenario("GW-03", title="5"), id="title-is-not-text"),
        pytest.param('owner = "someone"\n' + CATALOG, id="unknown-top-level-key"),
        pytest.param(CATALOG + scenario("gw-03"), id="id-in-the-wrong-form"),
    ],
)
def test_tr09_invalid_catalog_is_rejected(tmp_path: Path, catalog: str) -> None:
    report = generate(tmp_path, junit_report(passed("test_gw01_returns_answer")), catalog)

    assert report.exit_code == 2
    assert not report.path.exists()


# --- TR-11: failures outside the scenarios are never dropped -------------------


def test_tr11_failing_test_outside_the_scenarios_is_listed(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(
            passed("test_gw01_returns_answer"),
            failed("test_wheel_contains_the_package", "AssertionError: wheel is empty"),
        ),
    )

    assert report.exit_code == 0
    assert report.status("GW-01") == "PASS"
    listed = report.failures_outside_scenarios()
    assert len(listed) == 1
    assert "test_wheel_contains_the_package" in listed[0][0]
    assert "AssertionError: wheel is empty" in listed[0][1]


def test_tr11_failing_test_method_of_a_class_is_listed_with_its_class(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(
            passed("test_gw01_returns_answer"),
            errored("test_returns_answer", "boom", module="tests.test_gateway.TestGW01"),
        ),
    )

    listed = report.failures_outside_scenarios()
    assert len(listed) == 1
    assert "TestGW01" in listed[0][0]


def test_tr11_report_without_such_failures_says_there_are_none(tmp_path: Path) -> None:
    report = generate(tmp_path, junit_report(passed("test_gw01_returns_answer")))

    assert report.failures_outside_scenarios() == []
    assert "Failed tests that belong to no scenario: 0" in report.text


# --- TR-12: an incomplete run is refused ---------------------------------------


def test_tr12_collection_error_stops_the_report(tmp_path: Path) -> None:
    report = run_suite(
        tmp_path,
        {
            "tests/test_broken.py": """
                import module_that_does_not_exist


                def test_gw01_records_usage():
                    assert True
            """,
            "tests/test_ok.py": """
                def test_gw01_returns_answer():
                    assert True
            """,
        },
    )

    assert report.exit_code == 2
    assert not report.path.exists()


def test_tr12_module_skipped_at_collection_stops_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = run_suite(
        tmp_path,
        {
            "tests/test_optional.py": """
                import pytest

                pytest.importorskip("package_that_is_not_installed")


                def test_gw01_needs_the_optional_package():
                    raise AssertionError("would fail if it ran")
            """,
            "tests/test_ok.py": """
                def test_gw01_returns_answer():
                    assert True
            """,
        },
    )

    assert report.exit_code == 2
    assert not report.path.exists()
    assert "test_optional" in capsys.readouterr().err


def test_tr12_deselected_tests_stop_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = run_suite(
        tmp_path,
        {
            "pytest.ini": """
                [pytest]
                addopts = -k "not records_usage"
            """,
            "tests/test_gateway.py": """
                def test_gw01_returns_answer():
                    assert True


                def test_gw01_records_usage():
                    raise AssertionError("would fail if it ran")
            """,
        },
    )

    assert report.exit_code == 2
    assert not report.path.exists()
    assert "deselected" in capsys.readouterr().err


def test_tr12_run_that_collects_no_tests_stops_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = run_suite(tmp_path, {"tests/helpers.py": "VALUE = 1\n"})

    assert report.exit_code == 2
    assert not report.path.exists()
    assert "no tests were collected" in capsys.readouterr().err


@pytest.mark.parametrize(
    "record",
    [
        '<error message="collection failure">ImportError</error>',
        '<skipped type="pytest.skip" message="collection skipped">could not import</skipped>',
    ],
)
def test_tr12_collection_records_in_a_supplied_file_stop_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], record: str
) -> None:
    report = generate(
        tmp_path,
        junit_report(
            passed("test_gw01_returns_answer"),
            junit_case("tests.test_broken", record, module=""),
        ),
    )

    assert report.exit_code == 2
    assert not report.path.exists()
    assert "tests.test_broken" in capsys.readouterr().err


# --- TR-13: unreadable input ends in one clear error ---------------------------


@pytest.mark.parametrize(
    ("catalog", "junit_xml"),
    [
        pytest.param(None, junit_report(), id="catalog-missing"),
        pytest.param("[[scenario]\nid = ", junit_report(), id="catalog-is-not-toml"),
        pytest.param(CATALOG, None, id="junit-file-missing"),
        pytest.param(CATALOG, junit_report()[:120], id="junit-file-cut-off"),
        pytest.param(CATALOG, "", id="junit-file-empty"),
        pytest.param(CATALOG, "<html><body>not a report</body></html>", id="not-a-junit-file"),
    ],
)
def test_tr13_unreadable_input_gives_an_error_and_no_report(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    catalog: str | None,
    junit_xml: str | None,
) -> None:
    report = generate(tmp_path, junit_xml, catalog)

    assert report.exit_code == 2
    assert not report.path.exists()
    assert "gen_test_results:" in capsys.readouterr().err


def test_tr13_failed_generation_keeps_the_old_report_and_says_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old_report = tmp_path / "test-results.md"
    old_report.write_text("report of an earlier run\n", encoding="utf-8")

    report = generate(tmp_path, junit_report(passed("test_gw99_typo_in_the_id")))

    assert report.exit_code == 2
    assert old_report.read_text(encoding="utf-8") == "report of an earlier run\n"
    error_output = capsys.readouterr().err
    assert "test-results.md" in error_output
    assert "out of date" in error_output


# --- TR-14: counting ------------------------------------------------------------


def test_tr14_summary_counts_match_the_rows(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(
            passed("test_gw01_returns_answer"),
            failed("test_gw02_rejects_bad_token", "boom"),
        ),
        catalog=CATALOG + scenario("GW-03") + scenario("GW-04"),
    )

    assert report.summary() == {"PASS": 1, "FAIL": 1, "NOT RUN": 2}


def test_tr14_one_test_reported_twice_is_counted_once(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(
            passed("test_gw01_returns_answer"),
            errored("test_gw01_returns_answer", 'failed on teardown with "RuntimeError: db"'),
        ),
    )

    row = report.row("GW-01")
    assert row["status"] == "FAIL"
    assert row["actual"].startswith("0 of 1 ")
    assert "RuntimeError: db" in row["actual"]


def test_tr14_scenarios_of_one_section_share_one_heading(tmp_path: Path) -> None:
    catalog = (
        CATALOG.replace('A = "Gateway"', 'A = "Gateway"\nB = "Assistant"')
        + scenario("AS-01", section="B")
        + scenario("GW-03", section="A")
    )

    report = generate(tmp_path, junit_report(), catalog)

    assert report.text.count("## A. Gateway") == 1
    assert report.text.index("| GW-03 |") < report.text.index("## B. Assistant")
