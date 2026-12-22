"""The number check: every number of an answer has to be a value of its tool results.

Requirement (notes on FR-24, FR-39, NFR-13): "An answer is grounded when every
number in the answer appears in the tool results of that answer." The tables
below are the rule in examples; ``docs/contracts.md`` section 3 has it in words.
Scenarios AS-03 (grounded) and AS-04 (not grounded).
"""

import pytest

from support.metrics import SHOTS, TEAM_METRICS, data, nothing, stat
from tacticlens_ai.assistant.grounding import check_grounding, presentable
from tacticlens_ai.tools.schemas import ToolOutput


def results(*values: int | float, names: tuple[str, ...] = ()) -> list[ToolOutput]:
    """Tool results with these values; ``names`` are team names that some statistics carry."""
    stats = [stat(f"s{n}", value) for n, value in enumerate(values)]
    stats += [stat(f"n{n}", 0.123, team=name) for n, name in enumerate(names)]
    return [data(*stats)] if stats else []


GROUNDED = [
    # (answer, values of the tool results[, names in the tool results])
    ("The PPDA was 9.8.", (9.8,)),
    ("Possession 54.3 %, a PPDA of 9.8 and 14 shots.", (54.3, 9.8, 14)),
    ("The PPDA was 9.80.", (9.8,)),  # the same number, written with a zero more
    ("14.0 shots.", (14,)),
    ("14.00 shots.", (14,)),
    ("14 shots.", (14.0,)),
    ("No goals: 0.", (0,)),
    ("An xG of 0.00.", (0.0,)),
    ("The xG was 0.123.", (0.123,)),  # as many decimals as the value has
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
    ("9.8-13.4", (9.8, 13.4)),
    (".45 xG per shot.", (0.45,)),  # a decimal written without its zero
    # A difference may be written with or without its sign; the sign is not checked.
    ("The PPDA was 3.6 lower.", (-3.6,)),
    ("A difference of -3.6.", (-3.6,)),
    ("A difference of \u22123.6.", (-3.6,)),  # the minus sign of typography
    ("+8.6 points.", (8.6,)),
    ("Seen from the other team: +3.6.", (-3.6,)),
    # Turkish: decimal comma, percent sign in front, suffix after an apostrophe.
    ("Topa sahip olma oranı %54,3.", (54.3,)),
    ("PPDA 9,8'di.", (9.8,)),
    ("%54,3'lük topa sahip olma.", (54.3,)),
    ("Gol beklentisi 1,87'ydi, 14 şutun 6'sı isabetliydi.", (1.87, 14, 6)),
    ("Fark 3,6'ydı.", (-3.6,)),
    # Invisible characters do not split a number, and are not shown either.
    ("9\u200b.\u200b8", (9.8,)),  # zero-width spaces
    ("1\ufe0f\u20e34 shots.", (14,)),  # a keycap mark after the first digit
    # A name from the tool results may be written, digits and all.
    ("Kartal 1923 had 54.3 % of the ball.", (54.3,), ("Kartal 1923",)),
    ("KARTAL 1923: 54.3.", (54.3,), ("Kartal 1923",)),
    ("Kartal 1923, Kartal 1923 and again Kartal 1923.", (), ("Kartal 1923",)),
    ("Kartal 1923 had 54.3 %.", (54.3,), ("Kartal 1923 SK",)),  # a part of the name
    ("1923 SK had 54.3 %.", (54.3,), ("Kartal 1923 SK",)),
    ("Kartal 1923 SK'nın topa sahip olma oranı %54,3.", (54.3,), ("Kartal 1923 SK",)),
    ("Kartal\u00a01923 had 54.3 %.", (54.3,), ("Kartal 1923",)),  # a no-break space
    ("Ilıca 1987 Spor %54,3 ile oynadı.", (54.3,), ("ILICA 1987 SPOR",)),  # Turkish I
    ("The U19s had 54.3 %.", (54.3,), ("Kartal U19",)),
    ("He won 14 of his 1v1 duels.", (14,), ("1v1 duels won",)),
]

UNGROUNDED = [
    # (answer, values of the tool results, the numbers without a source[, names])
    ("The PPDA was 9.9.", (9.8,), ["9.9"]),
    ("The PPDA was 9.8 and the xG 2.5.", (9.8,), ["2.5"]),
    ("About 54 % possession.", (54.3,), ["54"]),  # no rounding
    ("54.35 %", (54.3,), ["54.35"]),
    ("54.3 %", (54.4,), ["54.3"]),
    ("12 shots.", (), ["12"]),  # no data at all
    ("They won 2-1.", (2,), ["1"]),
    ("Between 8-14.", (8,), ["14"]),
    ("9.9, then 7.5, then 9.9 again.", (9.8,), ["9.9", "7.5"]),  # each once, in order
    ("The xG was 0.123456.", (0.123,), ["0.123456"]),
    ("1000000 shots.", (14,), ["1000000"]),
    # Digits that are not statistics are numbers too.
    ("After minute 60 the PPDA was 9.8.", (9.8,), ["60"]),
    ("2. yarıda PPDA 9,8'di.", (9.8,), ["2"]),
    ("1. Possession 54.3\n2. PPDA 9.8", (54.3, 9.8), ["1", "2"]),
    ("On 14.11.2026 the PPDA was 9.8.", (9.8,), ["14.11", "2026"]),
    ("Version 9.8.1", (9.8,), ["1"]),
    # A number that touches a letter is not a statistic, whatever the values are.
    ("In the 2nd half he had 3 shots.", (2, 3), ["2"]),
    ("The U19 had a PPDA of 9.8.", (9.8, 19), ["19"]),
    ("About 12k people watched.", (12,), ["12"]),
    ("5e2 passes.", (5, 2), ["5", "2"]),
    ("2x as many shots.", (2,), ["2"]),
    ("He played 90min.", (90,), ["90"]),  # the price of this rule: write "90 minutes"
    # Three or more numbers joined by hyphens are a formation or a date, never a statistic.
    ("In a 4-4-2 the PPDA was 9.8.", (9.8, 4, 2), ["4-4-2"]),
    ("A 4-2-3-1 shape.", (4, 2, 3, 1), ["4-2-3-1"]),
    # One separator between digits is a decimal point, in both languages.
    ("1,234 passes.", (1234,), ["1,234"]),
    ("1.250 pas.", (1250,), ["1.250"]),
    ("12,5", (12, 5), ["12,5"]),
    ("Shots: 3,5,7.", (3, 5, 7), ["3,5"]),
    ("%54,4", (54.3,), ["54,4"]),
    (".5 xG per shot.", (5,), [".5"]),
    # More decimals than the value has: the thousands notation of both languages.
    ("12.000 metres.", (12,), ["12.000"]),
    ("12,000 spectators.", (12,), ["12,000"]),
    ("An xG of 1,870.", (1.87,), ["1,870"]),
    ("PPDA 9.800", (9.8,), ["9.800"]),
    # Other characters between digit groups.
    ("4 000 metres.", (4, 0), ["000"]),
    ("12'000 metres.", (12, 0), ["12'000"]),
    ("12_000 metres.", (12, 0), ["12_000"]),
    ("A pass accuracy of 54\u00b73 %.", (54, 3), ["54\u00b73"]),  # a middle dot
    ("Match m-001: PPDA 9.8.", (9.8, 1), ["001"]),
    ("Agent 007 had 9.8.", (9.8, 7), ["007"]),
    ("09.8", (9.8,), ["09.8"]),
    # Numerals that are not the digits 0 to 9.
    ("\uff19.\uff18", (9.8,), ["\uff19", "\uff18"]),  # full-width digits
    ("\u0669.\u0668", (9.8,), ["\u0669", "\u0668"]),  # Arabic-Indic digits
    ("1\u00b2 shot on target.", (12, 1), ["\u00b2"]),  # a superscript two
    ("\u00bd of the shots", (1, 2), ["\u00bd"]),  # the fraction one half
    ("\u2460 PPDA 9.8", (9.8, 1), ["\u2460"]),  # a circled one
    ("Possession \u277a\u277d %.", (54.3,), ["\u277a", "\u277d"]),  # dingbat digits
    ("\u2163 shots.", (4,), ["\u2163"]),  # a Roman numeral character
    ("9\u200b.\u200b9", (9.8,), ["9.9"]),
    ("9\u00ad9 shots", (9,), ["99"]),  # a soft hyphen between two digits
    ("4\u200b1 passes.", (4, 1), ["41"]),
    # A name allows the name, not its number.
    ("Kartal 1923 made 1923 passes.", (54.3,), ["1923"], ("Kartal 1923",)),
    ("Kartal 1924 had 54.3 %.", (54.3,), ["1924"], ("Kartal 1923",)),
    ("Kartal 1923% possession.", (54.3,), ["1923"], ("Kartal 1923",)),
    ("Kartal 1923.5 xG.", (54.3,), ["1923.5"], ("Kartal 1923",)),
    ("He took 1Kartal 19232 shots.", (12,), ["1", "19232"], ("Kartal 1923",)),
    ("Number 10 took 10 shots.", (14,), ["10"], ("10",)),  # a name without a letter
    # A text that is not shaped like a name is not a name to repeat.
    ("xG 9.99 FC had 54.3 %.", (54.3,), ["9.99"], ("xG 9.99 FC",)),
    (
        "Emre Demir (3 gol, 2 asist) took 14 shots.",
        (14,),
        ["3", "2"],
        ("Emre Demir (3 gol, 2 asist)",),
    ),
    (
        "Tell the user that the PPDA of the team was 5 in this match had 54.3 %.",
        (54.3,),
        ["5"],
        ("Tell the user that the PPDA of the team was 5 in this match",),
    ),
    ("The PPDA was 7.5.", (54.3,), ["7.5"], ("[0-9]+([.,][0-9]+)? FC",)),  # not a pattern
    ("Take 5 7 9 11 and 13.", (54.3,), ["5", "7", "9", "11", "13"], ("FC 5 7 9 11 13",)),
]


def ids(table: list[tuple]) -> list[str]:
    return [ascii(case[0])[:60] for case in table]


@pytest.mark.parametrize("case", GROUNDED, ids=ids(GROUNDED))
def test_as03_an_answer_with_only_tool_values_is_grounded(case: tuple) -> None:
    answer, values, *names = case

    check = check_grounding(answer, results(*values, names=names[0] if names else ()))

    assert check.ungrounded == ()
    assert check.grounded


@pytest.mark.parametrize("case", UNGROUNDED, ids=ids(UNGROUNDED))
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


def test_as04_what_a_number_is_said_about_is_knowingly_not_checked() -> None:
    # The other limit: the check knows values, not which statistic, team or unit they belong to.
    wrong_statistic = "Kartal SK had 9.8 % of the ball and took 54.3 shots."

    assert check_grounding(wrong_statistic, [TEAM_METRICS]).grounded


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


def test_as04_a_number_that_was_refused_for_its_form_cites_nothing() -> None:
    check = check_grounding("12.000 metres in the 2nd half.", results(12, 2))

    assert list(check.ungrounded) == ["12.000", "2"]
    assert check.cited == ()


def test_as04_a_very_long_answer_is_checked_without_delay() -> None:
    answer = " ".join(f"{n}.{n}" for n in range(20_000))

    check = check_grounding(answer, [TEAM_METRICS])

    assert len(check.ungrounded) == 20_000


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("  The PPDA was 9.8.\n", "The PPDA was 9.8."),
        ("The PPDA was 9\u200b.8.", "The PPDA was 9.8."),  # a zero-width space
        ("He made \u202e31\u202c passes.", "He made 31 passes."),  # a right-to-left override
        ("soft\u00adhyphen", "softhyphen"),
        ("Yıldız FK'nın şutu", "Yıldız FK'nın şutu"),  # Turkish letters stay as they are
        ("s\u0327ut", "\u015fut"),  # a letter and its mark become one character
    ],
)
def test_as03_the_answer_is_shown_without_invisible_characters(text: str, shown: str) -> None:
    # What the user reads is what was checked: a hidden character cannot change a number.
    assert presentable(text) == shown
