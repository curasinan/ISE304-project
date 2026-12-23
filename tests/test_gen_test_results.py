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
        [
            *("--root", str(tmp_path), "--catalog", str(catalog_path)),
            *("--junit", str(junit_path), "--out", str(out_path)),
        ]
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
    assert report.row("GW-02")["actual"] == "No linked test ran"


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
    assert row["actual"] == (
        "1 of 2 linked tests passed; `test_gw01_records_usage` failed: AssertionError: cost is None"
    )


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
        "test_gw_2_one_digit_after_an_underscore",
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
            passed("test_helper_used_by_test_gw02_is_not_linked"),
            passed("test_gw01_returns_answer"),
        ),
    )

    assert report.exit_code == 0
    assert report.status("GW-01") == "PASS"
    assert report.row("GW-01")["actual"].startswith("1 of 1 ")
    assert report.status("GW-02") == "NOT RUN"


def test_tr05_every_wrongly_named_test_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = generate(
        tmp_path,
        junit_report(passed("test_gw99_typo_in_the_id"), passed("test_GW02_upper_case")),
    )

    assert report.exit_code == 2
    error_output = capsys.readouterr().err
    assert "test_gw99_typo_in_the_id" in error_output
    assert "test_GW02_upper_case" in error_output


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
    assert "The generator ran pytest itself" in report.text
    assert "exit code 1" in report.text
    assert "2 tests were collected and every one of them ran" in report.text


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


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        # Python would drop the assert statement of the helper module below.
        ("PYTHONOPTIMIZE", "1"),
        # pytest would refuse to start because it cannot import this plugin.
        ("PYTEST_PLUGINS", "plugin_that_is_not_installed"),
    ],
)
def test_tr06_settings_left_in_the_shell_do_not_change_what_the_run_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    monkeypatch.setenv(variable, value)

    report = run_suite(
        tmp_path,
        {
            "tests/checks.py": """
                def check_status(status):
                    assert status == 401
            """,
            "tests/test_gateway.py": """
                from checks import check_status


                def test_gw02_rejects_bad_token():
                    check_status(200)
            """,
        },
    )

    assert report.exit_code == 0
    assert report.status("GW-02") == "FAIL"


def test_tr04_unexpected_pass_of_an_expected_failure_is_not_a_pass(tmp_path: Path) -> None:
    report = run_suite(
        tmp_path,
        {
            "tests/test_gateway.py": """
                import pytest


                @pytest.mark.xfail(reason="known bug")
                def test_gw01_returns_answer():
                    assert True
            """,
        },
    )

    assert report.exit_code == 0
    assert report.status("GW-01") == "FAIL"
    assert "XPASS" in report.row("GW-01")["actual"]


# --- TR-07: what the report says about its source -----------------------------


def test_tr07_report_states_when_the_recorded_run_happened(tmp_path: Path) -> None:
    report = generate(tmp_path, junit_report(passed("test_gw01_returns_answer")))

    assert "2026-12-22T21:09:03" in report.text


def test_tr07_report_says_when_it_was_built_from_a_supplied_file(tmp_path: Path) -> None:
    report = generate(tmp_path, junit_report(passed("test_gw01_returns_answer")))

    assert "junit.xml" in report.text
    assert "The generator ran pytest itself" not in report.text
    assert "Read from a supplied JUnit file" in report.text
    assert "did not run the tests itself" in report.text
    assert "cannot tell whether this file covers the whole suite" in report.text
    assert str(tmp_path) not in report.text


def test_tr07_time_that_is_not_a_timestamp_is_not_copied_into_the_report(tmp_path: Path) -> None:
    junk = "yesterday. The generator ran pytest itself"
    report = generate(
        tmp_path,
        junit_report(passed("test_gw01_returns_answer")).replace(RUN_TIMESTAMP, junk),
    )

    assert report.exit_code == 0
    assert "unknown time" in report.text
    assert junk not in report.text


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


def test_tr08_emphasis_and_links_in_a_message_are_shown_literally(tmp_path: Path) -> None:
    message = "Gateway.__init__() got [x](http://e.invalid) **bold** ~~old~~"
    report = generate(tmp_path, junit_report(failed("test_gw02_rejects_bad_token", message)))

    shown = r"Gateway.\_\_init\_\_() got \[x\](http://e.invalid) \*\*bold\*\* \~\~old\~\~"
    assert shown in report.row("GW-02")["actual"]


def test_tr08_line_breaks_and_control_characters_in_a_title_stay_in_one_row(
    tmp_path: Path,
) -> None:
    catalog = CATALOG + scenario("GW-03", title='"first line\\n\\n  second\\u0000line"')

    report = generate(tmp_path, junit_report(), catalog)

    assert report.row("GW-03")["scenario"] == "first line second line"
    assert "\x00" not in report.text


def test_tr08_html_in_a_section_title_is_not_rendered(tmp_path: Path) -> None:
    catalog = CATALOG.replace('A = "Gateway"', 'A = "Gate<b>way"')

    report = generate(tmp_path, junit_report(), catalog)

    assert "## A. Gate&lt;b>way" in report.text


def test_tr08_long_failure_message_is_shortened(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(failed("test_gw02_rejects_bad_token", "response body was " + "x" * 2000)),
    )

    row = report.row("GW-02")
    assert "response body was xxx" in row["actual"]
    assert len(row["actual"]) < 400
    assert row["actual"].endswith("…")


def test_tr03_failure_without_a_message_says_so(tmp_path: Path) -> None:
    report = generate(tmp_path, junit_report(failed("test_gw02_rejects_bad_token", "")))

    assert report.row("GW-02")["actual"].endswith("failed: no message recorded")


def test_tr03_every_message_of_one_test_record_is_kept(tmp_path: Path) -> None:
    record = junit_case(
        "test_gw02_rejects_bad_token",
        '<failure message="AssertionError: wrong status">traceback</failure>'
        '<error message="RuntimeError: db">traceback</error>',
    )

    actual = generate(tmp_path, junit_report(record)).row("GW-02")["actual"]

    assert "AssertionError: wrong status" in actual
    assert "RuntimeError: db" in actual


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
        pytest.param(CATALOG + scenario("GW-001"), id="id-with-three-digits"),
        pytest.param(CATALOG + scenario("GW-01x"), id="id-with-a-trailing-letter"),
        pytest.param(CATALOG + scenario("GW-\uff10\uff13"), id="id-with-full-width-digits"),
        pytest.param(CATALOG + scenario("GW12-01"), id="prefix-is-another-prefix-plus-digits"),
        pytest.param(CATALOG + scenario("GW-03", title='"  "'), id="blank-title"),
        pytest.param(
            CATALOG + scenario("GW-03") + 'status = "PASS"\n', id="unknown-key-in-a-scenario"
        ),
        pytest.param(CATALOG.replace('A = "Gateway"', "A = 5"), id="section-title-is-not-text"),
        pytest.param(CATALOG.replace('A = "Gateway"', 'A = " "'), id="blank-section-title"),
        pytest.param(
            CATALOG.replace('[sections]\nA = "Gateway"', 'sections = "Gateway"'),
            id="sections-is-not-a-table",
        ),
        pytest.param(
            'scenario = ["GW-01"]\n[sections]\nA = "Gateway"\n', id="scenario-is-not-a-table"
        ),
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
    assert listed[0][1] == "failed: AssertionError: wheel is empty"
    assert "Failed tests that belong to no scenario: 1" in report.text


def test_tr11_pipe_in_the_message_of_such_a_failure_keeps_its_row_intact(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(failed("test_wheel_contains_the_package", "assert 1 == 2 | PASS | x")),
    )

    listed = report.failures_outside_scenarios()
    assert len(listed) == 1
    assert len(listed[0]) == 2


def test_tr11_skipped_test_outside_the_scenarios_is_not_listed_as_failed(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(
            passed("test_gw01_returns_answer"),
            skipped("test_wheel_contains_the_package", "needs the build tool"),
        ),
    )

    assert report.failures_outside_scenarios() == []
    assert "Failed tests that belong to no scenario: 0" in report.text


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


def test_tr12_collection_error_stops_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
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
    error_output = capsys.readouterr().err
    assert "exit code 2" in error_output
    assert "test_broken" in error_output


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


COLLECTION_FAILURE = '<error message="collection failure">ImportError</error>'
COLLECTION_SKIP = (
    '<skipped type="pytest.skip" message="collection skipped">could not import</skipped>'
)


@pytest.mark.parametrize(
    ("record", "module"),
    [
        (COLLECTION_FAILURE, ""),
        (COLLECTION_SKIP, ""),
        # With pytest's junit_prefix option the record carries the prefix as its class name.
        (COLLECTION_FAILURE, "prefix"),
        (COLLECTION_SKIP, "prefix"),
        # A module that failed for another reason before any of its tests ran.
        ('<error message="some other problem">details</error>', ""),
    ],
)
def test_tr12_collection_records_in_a_supplied_file_stop_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], record: str, module: str
) -> None:
    report = generate(
        tmp_path,
        junit_report(
            passed("test_gw01_returns_answer"),
            junit_case("tests.test_broken", record, module=module),
        ),
    )

    assert report.exit_code == 2
    assert not report.path.exists()
    assert "tests.test_broken" in capsys.readouterr().err


def test_tr12_record_without_a_test_name_stops_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # pytest writes such a record when a test ends the whole run with pytest.exit().
    report = generate(
        tmp_path,
        junit_report(passed("test_gw01_returns_answer"), '<testcase time="0.000" />'),
    )

    assert report.exit_code == 2
    assert not report.path.exists()
    assert "without a test name" in capsys.readouterr().err


TWO_TESTS = {
    "tests/test_a.py": """
        def test_gw01_returns_answer():
            assert True
    """,
    "tests/test_b.py": """
        def test_gw02_rejects_bad_token():
            raise AssertionError("would fail if it ran")
    """,
}


def pytest_ini(addopts: str) -> dict[str, str]:
    return {"pytest.ini": f"[pytest]\naddopts = {addopts}\n"}


@pytest.mark.parametrize(
    ("extra_files", "cause"),
    [
        pytest.param(pytest_ini('-q -q -k "not rejects"'), "deselected", id="deselected-quietly"),
        pytest.param(pytest_ini("--lf"), "--lf", id="last-failed-only"),
        pytest.param(pytest_ini("--ignore=tests/test_b.py"), "--ignore", id="file-ignored"),
        pytest.param(pytest_ini("tests/test_a.py"), "test paths", id="paths-in-the-options"),
        pytest.param(pytest_ini("--setup-only"), "ran to the end", id="setup-only"),
        pytest.param(pytest_ini("--collect-only"), "ran to the end", id="collect-only"),
        pytest.param(
            {
                "conftest.py": """
                    import pytest


                    def pytest_runtest_logfinish(nodeid):
                        if "returns_answer" in nodeid:
                            pytest.exit("time budget used up", returncode=0)
                """
            },
            "ran to the end",
            id="run-ended-early-by-a-hook",
        ),
        pytest.param(
            {
                "tests/test_a.py": """
                    def test_gw01_returns_answer(request):
                        request.session.shouldfail = "stop now"
                """
            },
            "ran to the end",
            id="run-stopped-by-a-test",
        ),
        pytest.param(
            {
                "tests/test_a.py": """
                    import os


                    def test_gw01_returns_answer():
                        os._exit(0)
                """
            },
            "without writing its results",
            id="pytest-killed",
        ),
    ],
)
def test_tr12_run_narrowed_or_cut_short_stops_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra_files: dict[str, str], cause: str
) -> None:
    report = run_suite(tmp_path, {**TWO_TESTS, **extra_files})

    assert report.exit_code == 2
    assert not report.path.exists()
    assert cause in capsys.readouterr().err


@pytest.mark.parametrize(
    ("extra_files", "cause"),
    [
        pytest.param(
            pytest_ini("--no-such-option"), "usage or configuration error", id="usage-error"
        ),
        pytest.param(
            {
                "conftest.py": """
                    def pytest_collection_modifyitems(items):
                        raise RuntimeError("broken plugin")
                """
            },
            "internal error in pytest",
            id="internal-error",
        ),
    ],
)
def test_tr12_pytest_that_did_not_end_normally_stops_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra_files: dict[str, str], cause: str
) -> None:
    report = run_suite(tmp_path, {**TWO_TESTS, **extra_files})

    assert report.exit_code == 2
    assert not report.path.exists()
    assert cause in capsys.readouterr().err


def test_tr12_empty_run_that_reports_success_stops_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = run_suite(
        tmp_path,
        {
            "conftest.py": """
                def pytest_sessionfinish(session):
                    session.exitstatus = 0
            """,
            "tests/helpers.py": "VALUE = 1\n",
        },
    )

    assert report.exit_code == 2
    assert not report.path.exists()
    assert "no tests were collected" in capsys.readouterr().err


def test_tr04_skipped_test_and_fixture_error_in_a_real_run_are_reported(tmp_path: Path) -> None:
    report = run_suite(
        tmp_path,
        {
            "tests/test_gateway.py": """
                import pytest


                @pytest.mark.skip(reason="no local model")
                def test_gw01_returns_answer():
                    assert True


                @pytest.fixture
                def broken():
                    raise RuntimeError("fixture broke")


                def test_gw02_rejects_bad_token(broken):
                    assert True
            """,
        },
    )

    assert report.exit_code == 0
    assert report.status("GW-01") == "NOT RUN"
    assert report.status("GW-02") == "FAIL"
    assert "fixture broke" in report.row("GW-02")["actual"]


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


def test_tr13_catalog_that_is_not_utf8_gives_an_error_and_no_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    catalog_path = tmp_path / "scenarios.toml"
    catalog_path.write_bytes(CATALOG.replace("Gateway", "Gate\u00e9way").encode("latin-1"))
    junit_path = tmp_path / "junit.xml"
    junit_path.write_text(junit_report(), encoding="utf-8")
    out_path = tmp_path / "test-results.md"

    exit_code = gen_test_results.main(
        [
            *("--root", str(tmp_path), "--catalog", str(catalog_path)),
            *("--junit", str(junit_path), "--out", str(out_path)),
        ]
    )

    assert exit_code == 2
    assert not out_path.exists()
    assert "UTF-8" in capsys.readouterr().err


def test_tr13_project_directory_that_does_not_exist_gives_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    catalog_path = tmp_path / "scenarios.toml"
    catalog_path.write_text(CATALOG, encoding="utf-8")

    exit_code = gen_test_results.main(
        ["--root", str(tmp_path / "missing"), "--catalog", str(catalog_path)]
    )

    assert exit_code == 2
    assert "is not a directory" in capsys.readouterr().err


def test_tr13_report_that_cannot_be_written_gives_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    catalog_path = tmp_path / "scenarios.toml"
    catalog_path.write_text(CATALOG, encoding="utf-8")
    junit_path = tmp_path / "junit.xml"
    junit_path.write_text(junit_report(), encoding="utf-8")
    out_path = tmp_path / "a-directory"
    out_path.mkdir()

    exit_code = gen_test_results.main(
        [
            *("--root", str(tmp_path), "--catalog", str(catalog_path)),
            *("--junit", str(junit_path), "--out", str(out_path)),
        ]
    )

    assert exit_code == 2
    assert "gen_test_results:" in capsys.readouterr().err
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "a-directory",
        "junit.xml",
        "scenarios.toml",
    ]


def test_tr13_failure_while_writing_leaves_the_old_report_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    old_report = tmp_path / "test-results.md"
    old_report.write_text("report of an earlier run\n", encoding="utf-8")

    def disk_full(source: object, target: object) -> None:
        raise OSError("No space left on device")

    monkeypatch.setattr(gen_test_results.os, "replace", disk_full)

    report = generate(tmp_path, junit_report(passed("test_gw01_returns_answer")))

    assert report.exit_code == 2
    assert old_report.read_text(encoding="utf-8") == "report of an earlier run\n"
    assert "No space left on device" in capsys.readouterr().err
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "junit.xml",
        "scenarios.toml",
        "test-results.md",
    ]


def test_tr13_new_report_replaces_the_old_one_completely(tmp_path: Path) -> None:
    old_report = tmp_path / "test-results.md"
    old_report.write_text("report of an earlier run\n" * 500, encoding="utf-8")

    report = generate(tmp_path, junit_report(passed("test_gw01_returns_answer")))

    assert report.exit_code == 0
    assert "report of an earlier run" not in report.text
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "junit.xml",
        "scenarios.toml",
        "test-results.md",
    ]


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


def test_tr14_report_states_how_many_tests_ran_and_how_many_are_linked(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(
            passed("test_gw01_returns_answer"),
            passed("test_gw02_rejects_bad_token"),
            passed("test_installed_version_matches_package_version"),
        ),
    )

    assert "The run has 3 test cases; 2 of them are linked" in report.text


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


def test_tr14_both_messages_of_a_test_that_failed_twice_are_kept(tmp_path: Path) -> None:
    report = generate(
        tmp_path,
        junit_report(
            failed("test_gw01_returns_answer", "AssertionError: wrong answer"),
            errored("test_gw01_returns_answer", 'failed on teardown with "RuntimeError: db"'),
        ),
    )

    actual = report.row("GW-01")["actual"]
    assert actual.startswith("0 of 1 ")
    assert "AssertionError: wrong answer" in actual
    assert "RuntimeError: db" in actual


@pytest.mark.parametrize("skipped_record_first", [True, False])
@pytest.mark.parametrize("kind", ["pytest.skip", "pytest.xfail"])
def test_tr14_test_reported_as_passed_and_as_skipped_is_not_a_pass(
    tmp_path: Path, skipped_record_first: bool, kind: str
) -> None:
    records = [
        skipped("test_gw01_returns_answer", "no local model", kind=kind),
        passed("test_gw01_returns_answer"),
    ]
    if not skipped_record_first:
        records.reverse()

    report = generate(tmp_path, junit_report(*records))

    assert report.status("GW-01") == "NOT RUN"
    assert report.row("GW-01")["actual"].startswith("0 of 1 ")


def test_tr14_scenarios_of_one_section_share_one_heading(tmp_path: Path) -> None:
    catalog = (
        CATALOG.replace('A = "Gateway"', 'A = "Gateway"\nB = "Assistant"')
        + scenario("AS-01", section="B")
        + scenario("GW-03", section="A")
    )

    report = generate(tmp_path, junit_report(), catalog)

    assert report.text.count("## A. Gateway") == 1
    assert report.text.index("| GW-03 |") < report.text.index("## B. Assistant")


def test_tr14_section_without_scenarios_gets_no_heading(tmp_path: Path) -> None:
    catalog = CATALOG.replace('A = "Gateway"', 'A = "Gateway"\nC = "Evaluation"')

    report = generate(tmp_path, junit_report(), catalog)

    assert report.exit_code == 0
    assert "## C." not in report.text


# --- shapes of the result file ---------------------------------------------------


def test_tr03_failure_inside_a_nested_suite_is_found(tmp_path: Path) -> None:
    nested = junit_report(
        '<testsuite name="inner">' + failed("test_gw02_rejects_bad_token", "boom") + "</testsuite>"
    )

    report = generate(tmp_path, nested)

    assert report.status("GW-02") == "FAIL"


def test_tr02_result_file_with_a_single_suite_as_its_root_is_read(tmp_path: Path) -> None:
    single_suite = (
        junit_report(passed("test_gw01_returns_answer"))
        .replace('<testsuites name="pytest tests">', "")
        .replace("</testsuites>", "")
    )

    report = generate(tmp_path, single_suite)

    assert report.status("GW-01") == "PASS"
    assert "2026-12-22T21:09:03" in report.text
