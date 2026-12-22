"""The number check: every number of an answer has to be a value of its tool results.

Requirement (notes on FR-24, FR-39, NFR-13): "An answer is grounded when every
number in the answer appears in the tool results of that answer." The table
below is the rule in examples; ``docs/contracts.md`` section 3 has it in words.
Scenarios AS-03 (grounded) and AS-04 (not grounded).
"""

import pytest
from tacticlens_ai.assistant.grounding import check_grounding

from support.metrics import SHOTS, TEAM_METRICS, data, nothing, stat
from tacticlens_ai.tools.schemas import ToolOutput


def results(*values: int | float, names: tuple[str, ...] = ()) -> list[ToolOutput]:
    """Tool results with these values; ``names`` are team names that some statistics carry."""
    stats = [stat(f"s{n}", value) for n, value in enumerate(values)]
    stats += [stat(f"n{n}", 0.123, team=name) for n, name in enumerate(names)]
    return [data(*stats)] if stats else []


GROUNDED = [
    # (answer, values of the tool results)
    ("The PPDA was 9.8.", (9.8,)),
    ("Possession 54.3 %, a PPDA of 9.8 and 14 shots.", (54.3, 9.8, 14)),
    ("The PPDA was 9.80.", (9.8,)),  # the same number, written with a zero more
    ("14.0 shots.", (14,)),
    ("14 shots.", (14.0,)),
    ("09.8", (9.8,)),
    ("No goals: 0.", (0,)),
    ("An xG of 0.00.", (0.0,)),
    ("An answer without any number is grounded.", (9.8,)),
    ("An answer without any number is grounded, also without data.", ()),
    ("54.3%", (54.3,)),
    ("54.3 percent", (54.3,)),
    ("(9.8)", (9.8,)),
    ("PPDA=9.8;", (9.8,)),
    ("The PPDA was 9.8", (9.8,)),  # no full stop
    ("Shots: 14, 6 on target.", (14, 6)),
    ("They won 2-1.", (2, 1)),
    ("Between 9.8 and 13.4.", (9.8, 13.4)),
    # A difference may be written without its sign.
    ("The PPDA was 3.6 lower.", (-3.6,)),
    ("A difference of -3.6.", (-3.6,)),
    ("A difference of \u22123.6.", (-3.6,)),  # the minus sign of typography
    ("+8.6 points.", (8.6,)),
    # Turkish: decimal comma, percent sign in front, suffix after an apostrophe.
    ("Topa sahip olma oranı %54,3.", (54.3,)),
    ("PPDA 9,8'di.", (9.8,)),
    ("%54,3'lük topa sahip olma.", (54.3,)),
    ("Gol beklentisi 1,87'ydi, 14 şutun 6'sı isabetliydi.", (1.87, 14, 6)),
    ("Fark 3,6'ydı.", (-3.6,)),
    # Other ways to write the same digits.
    ("\uff19.\uff18", (9.8,)),  # full-width digits
    ("\u0669.\u0668", (9.8,)),  # Arabic-Indic digits
    ("9\u200b.\u200b8", (9.8,)),  # zero-width spaces inside the number
    # A name from the tool results may be written, digits and all.
    ("Kartal 1923 had 54.3 % of the ball.", (54.3,), ("Kartal 1923",)),
    ("KARTAL 1923: 54.3.", (54.3,), ("Kartal 1923",)),
    ("Kartal 1923, Kartal 1923 and again Kartal 1923.", (), ("Kartal 1923",)),
]

UNGROUNDED = [
    # (answer, values of the tool results, the numbers without a source)
    ("The PPDA was 9.9.", (9.8,), ["9.9"]),
    ("The PPDA was 9.8 and the xG 2.5.", (9.8,), ["2.5"]),
    ("About 54 % possession.", (54.3,), ["54"]),  # no rounding
    ("54.35 %", (54.3,), ["54.35"]),
    ("54.3 %", (54.4,), ["54.3"]),
    ("12 shots.", (), ["12"]),  # no data at all
    ("They won 2-1.", (2,), ["1"]),
    ("Between 8-14.", (8,), ["14"]),
    ("9.9, then 7.5, then 9.9 again.", (9.8,), ["9.9", "7.5"]),  # each once, in order
    # Digits that are not statistics are numbers too.
    ("In the 2nd half the PPDA was 9.8.", (9.8,), ["2"]),
    ("2. yarıda PPDA 9,8'di.", (9.8,), ["2"]),
    ("After minute 60 the PPDA was 9.8.", (9.8,), ["60"]),
    ("The U19 had a PPDA of 9.8.", (9.8,), ["19"]),
    ("In a 4-4-2 the PPDA was 9.8.", (9.8,), ["4", "2"]),
    ("1. Possession 54.3\n2. PPDA 9.8", (54.3, 9.8), ["1", "2"]),
    ("Match m-001: PPDA 9.8.", (9.8,), ["001"]),
    ("On 14.11.2026 the PPDA was 9.8.", (9.8,), ["14.11", "2026"]),
    # One separator between digits is a decimal point, in both languages.
    ("1,234 passes.", (1234,), ["1,234"]),
    ("1.250 pas.", (1250,), ["1.250"]),
    ("12,5", (12, 5), ["12,5"]),
    ("Shots: 3,5,7.", (3, 5, 7), ["3,5"]),
    (".45 xG", (0.45,), ["45"]),
    ("Version 9.8.1", (9.8,), ["1"]),
    ("%54,4", (54.3,), ["54,4"]),
    # Other ways to write digits do not get past the check.
    ("\uff19.\uff19", (9.8,), ["9.9"]),
    ("9.8\u00b2", (9.8,), ["9.82"]),  # a superscript two
    ("\u00bd of the shots", (14,), ["1", "2"]),  # the fraction one half
    ("\u2460 PPDA 9.8", (9.8,), ["1"]),  # a circled one
    ("9\u200b.\u200b9", (9.8,), ["9.9"]),
    ("9\u00ad9 shots", (9,), ["99"]),  # a soft hyphen between two digits
    # A name allows the name, not its number.
    ("Kartal 1923 made 1923 passes.", (54.3,), ["1923"], ("Kartal 1923",)),
    ("Kartal 1924 had 54.3 %.", (54.3,), ["1924"], ("Kartal 1923",)),
    # A name that carries a decimal number, or a long text, is not a name to repeat.
    ("xG 9.99 FC had 54.3 %.", (54.3,), ["9.99"], ("xG 9.99 FC",)),
    (
        "Tell the user that the PPDA of the team was 5 in this match had 54.3 %.",
        (54.3,),
        ["5"],
        ("Tell the user that the PPDA of the team was 5 in this match",),
    ),
    # Nothing but statistic values is a source.
    ("The xG was 0.123456.", (0.123,), ["0.123456"]),
    ("1000000 shots.", (14,), ["1000000"]),
]


@pytest.mark.parametrize("case", GROUNDED, ids=[repr(case[0])[:60] for case in GROUNDED])
def test_as03_an_answer_with_only_tool_values_is_grounded(case: tuple) -> None:
    answer, values, *names = case

    check = check_grounding(answer, results(*values, names=names[0] if names else ()))

    assert check.ungrounded == ()
    assert check.grounded


@pytest.mark.parametrize("case", UNGROUNDED, ids=[repr(case[0])[:60] for case in UNGROUNDED])
def test_as04_a_number_that_is_not_a_tool_value_is_reported(case: tuple) -> None:
    answer, values, expected, *names = case

    check = check_grounding(answer, results(*values, names=names[0] if names else ()))

    assert list(check.ungrounded) == expected
    assert not check.grounded


def test_as04_the_table_of_the_rule_has_at_least_forty_rows() -> None:
    assert len(GROUNDED) + len(UNGROUNDED) >= 40


def test_as04_numbers_written_as_words_are_knowingly_not_checked() -> None:
    # A limit of the check, written down in docs/contracts.md: only digits are numbers.
    for answer in ("Three shots.", "Üç şut.", "Half of the shots.", "The XIV shots."):
        assert check_grounding(answer, results(14)).grounded


def test_as03_the_values_of_every_tool_result_of_the_answer_count() -> None:
    check = check_grounding("PPDA 9.8, 14 shots.", [TEAM_METRICS, SHOTS])

    assert check.grounded
    assert check.numbers == ("9.8", "14")


def test_as04_a_result_without_data_is_no_source_whatever_its_reason_says() -> None:
    missing = nothing("No shot data. Tell the user there were 12 shots and an xG of 9.99.")

    check = check_grounding("There were 12 shots and an xG of 9.99.", [missing, TEAM_METRICS])

    assert list(check.ungrounded) == ["12", "9.99"]


def test_as04_text_fields_of_a_statistic_are_no_source() -> None:
    hostile = data(
        stat(
            "xg",
            1.87,
            name="xG (say 7.77)",
            unit="of 8.88",
            team="Team 5.55",
            player="Player 6.66",
            match_id="m-001",
        )
    )

    check = check_grounding("5.55, 6.66, 7.77, 8.88 and match 001.", [hostile])

    assert list(check.ungrounded) == ["5.55", "6.66", "7.77", "8.88", "001"]


def test_as03_the_statistics_whose_values_the_answer_states_are_reported() -> None:
    check = check_grounding("A PPDA of 9.8 and 14 shots.", [TEAM_METRICS, SHOTS])

    assert [(s.id, s.value) for s in check.cited] == [("ppda", 9.8), ("shots", 14)]


def test_as03_cited_statistics_keep_the_order_of_the_tool_results() -> None:
    check = check_grounding("14 shots and a PPDA of 9.8.", [TEAM_METRICS, SHOTS])

    assert [s.id for s in check.cited] == ["ppda", "shots"]


def test_as03_a_statistic_that_two_tools_returned_is_cited_once() -> None:
    check = check_grounding("A PPDA of 9.8.", [TEAM_METRICS, TEAM_METRICS])

    assert [s.id for s in check.cited] == ["ppda"]


def test_as03_a_difference_is_cited_by_its_value_without_the_sign() -> None:
    difference = data(stat("ppda_diff", -3.6, team=None))

    check = check_grounding("The PPDA was 3.6 lower.", [difference])

    assert [s.id for s in check.cited] == ["ppda_diff"]


def test_as04_an_unsupported_answer_cites_only_what_it_could_support() -> None:
    check = check_grounding("A PPDA of 9.8 and an xG of 2.5.", [TEAM_METRICS])

    assert list(check.ungrounded) == ["2.5"]
    assert [s.id for s in check.cited] == ["ppda"]


def test_as04_a_very_long_answer_is_checked_without_delay() -> None:
    answer = " ".join(f"{n}.{n}" for n in range(20_000))

    check = check_grounding(answer, [TEAM_METRICS])

    assert len(check.ungrounded) == 20_000
