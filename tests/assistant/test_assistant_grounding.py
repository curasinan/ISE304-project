"""The number check: every number of an answer has to be a value of its tool results.

Requirement (notes on FR-24, FR-39, NFR-13): "An answer is grounded when every
number in the answer appears in the tool results of that answer." The tables
below are the rule in examples; ``docs/contracts.md`` section 3 has it in words.
Scenarios AS-03 (grounded) and AS-04 (not grounded).
"""

import time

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
    ("Kartal U-17 had 54.3 %.", (54.3,), ("Kartal U-17",)),
    ("Kartal 1923 U19 and the U19 of Kartal 1923.", (), ("Kartal 1923 U19",)),
    ("Karşıyaka 1912 %54,3 ile oynadı.", (54.3,), ("Karşıyaka 1912 Gençlik ve Spor Kulübü",)),
    ("_Kartal 1923_ and *Kartal 1923* had 54.3 %.", (54.3,), ("Kartal 1923",)),
    # Turkish writes the percent sign in front of the value, so it can follow a name.
    ("Kartal U19 %54,3 topa sahip oldu.", (54.3,), ("Kartal U19",)),
    ("Kartal 1923 % 54,3 topa sahip oldu.", (54.3,), ("Kartal 1923",)),
    # Clubs named after the number of their province.
    ("24 Erzincanspor %54,3 topa sahip oldu.", (54.3,), ("24 Erzincanspor",)),
    ("1461 Trabzon'un PPDA değeri 9,8'di.", (9.8,), ("1461 Trabzon FK",)),
    ("24 Erzincanspor had 9.8.", (9.8,), ("24 ERZİNCANSPOR",)),
    # Two numbers side by side are two values, however they are written.
    ("They won 2\u20131.", (2, 1)),
    ("9.8\u201313.4", (9.8, 13.4)),
    ("They won 2-1 - 14 shots to 9.", (2, 1, 14, 9)),
    ("Shots: 14 (6 on target), 14/6, 14(6), 14:6, 14|6.", (14, 6)),
    ("- 14\n- 6\n- 2", (14, 6, 2)),  # a list, not a formation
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
    # The same digits once in a refused form and once as a value: refused.
    ("In the 2nd half he had 2 shots.", (2,), ["2"]),
    ("He had 2 shots in the 2nd half.", (2,), ["2"]),
    # Three or more numbers joined by hyphens are a formation or a date, never a statistic.
    ("In a 4-4-2 the PPDA was 9.8.", (9.8, 4, 2), ["4-4-2"]),
    ("A 4-2-3-1 shape.", (4, 2, 3, 1), ["4-2-3-1"]),
    ("A 3\u20135\u20132 shape.", (3, 5, 2), ["3\u20135\u20132"]),  # en dashes
    ("A 3\u20115\u20112 shape.", (3, 5, 2), ["3\u20115\u20112"]),  # no-break hyphens
    ("A 3\u22125\u22122 shape.", (3, 5, 2), ["3\u22125\u22122"]),  # minus signs
    ("A 3 - 5 - 2 shape.", (3, 5, 2), ["3 - 5 - 2"]),
    ("A 3 \u2013 5 \u2013 2 shape.", (3, 5, 2), ["3 \u2013 5 \u2013 2"]),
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
    ("He ran 12\u2019500 metres.", (12, 500), ["12\u2019500"]),  # a typographic apostrophe
    ("An xG of 1\u201a87.", (1, 87), ["1\u201a87"]),  # a low quotation mark
    ("An xG of 1\u066b87.", (1, 87), ["1\u066b87"]),  # the Arabic decimal separator
    ("He ran 12\u066c500 metres.", (12, 500), ["12\u066c500"]),  # and the thousands one
    ("3\u20444 of the shots.", (3, 4), ["3\u20444"]),  # a fraction slash
    ("He ran 12\u02bc500 metres.", (12, 500), ["12", "500"]),  # an apostrophe that is a letter
    ("A PPDA of 14\u20246.", (14, 6), ["14\u20246"]),  # a one dot leader
    ("A PPDA of 14\uff0e6.", (14, 6), ["14\uff0e6"]),  # a full-width full stop
    ("A PPDA of 14\uff0c6.", (14, 6), ["14\uff0c6"]),  # a full-width comma
    ("A PPDA of 14\u20326.", (14, 6), ["14\u20326"]),  # a prime
    ("A PPDA of 14\u22c56.", (14, 6), ["14\u22c56"]),  # a dot operator
    ("14\x016 passes.", (14, 6), ["146"]),  # a control character is not shown
    ("14\ue0006 passes.", (14, 6), ["146"]),  # neither is a private-use character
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
    ("\U0001f51f goals.", (2,), ["\U0001f51f"]),  # a keycap ten
    ("\U0001f4af passes.", (2,), ["\U0001f4af"]),  # hundred points
    ("\u2684 shots.", (5,), ["\u2684"]),  # a die with five eyes
    ("Matchday \u33f4.", (21,), ["\u33f4"]),  # a sign that is "21" and a word in one
    ("12\u24da people.", (12,), ["12"]),  # a circled k
    ("12\uff4b people.", (12,), ["12"]),  # a full-width k
    ("9\u03268 passes.", (9, 8), ["98"]),  # a comma below the first digit is not shown
    ("9\u200b.\u200b9", (9.8,), ["9.9"]),
    ("9\u00ad9 shots", (9,), ["99"]),  # a soft hyphen between two digits
    ("4\u200b1 passes.", (4, 1), ["41"]),
    # A name allows the name, not its number.
    ("Kartal 1923 made 1923 passes.", (54.3,), ["1923"], ("Kartal 1923",)),
    ("Kartal 1924 had 54.3 %.", (54.3,), ["1924"], ("Kartal 1923",)),
    ("Kartal 1923% possession.", (54.3,), ["1923"], ("Kartal 1923",)),
    ("Kartal 1923.5 xG.", (54.3,), ["1923.5"], ("Kartal 1923",)),
    ("He took 1Kartal 19232 shots.", (12,), ["1", "19232"], ("Kartal 1923",)),
    ("Kartal 1923 %5 topa sahip oldu.", (54.3,), ["5"], ("Kartal 1923",)),
    ("Number 10 took 10 shots.", (14,), ["10"], ("10",)),  # a name without a letter
    ("Kartal 19235 shots.", (54.3,), ["19235"], ("Kartal 1923",)),
    ("541923 SK.", (54,), ["541923"], ("1923 SK",)),
    ("5.1923 SK.", (54,), ["5.1923"], ("1923 SK",)),
    ("NewKartal 1923.", (54.3,), ["1923"], ("Kartal 1923",)),  # another name
    ("Kartal 1923x.", (54.3,), ["1923"], ("Kartal 1923",)),
    # The neighbour of a year has to be a word without a number, and it has to be written.
    ("He took 2019 1923 shots.", (54.3,), ["2019", "1923"], ("Kartal 2019 1923",)),
    ("\u2460 1923 had 54.3.", (54.3,), ["\u2460", "1923"], ("\u2460 1923",)),
    ("A\u00b2 1923 had 54.3.", (54.3,), ["\u00b2", "1923"], ("A\u00b2 1923",)),
    ("In 1923 they had 54.3 %.", (54.3,), ["1923"], ("Kartal 1923",)),
    ("Kartal 1799 and 2100.", (54.3,), ["1799", "2100"], ("Kartal 1799 2100",)),
    ("Kartal 12345 had 54.3 %.", (54.3,), ["12345"], ("Kartal 12345",)),
    ("U199 and U19 had 54.3 %.", (54.3,), ["199"], ("Kartal U199", "Kartal U19")),
    # A number in front counts only with the next word, and only in front.
    ("24 kez.", (54.3,), ["24"], ("24 Kez FK",)),  # a word of three letters
    ("24 Kez.", (54.3,), ["24"], ("24 Kez FK",)),
    ("24 passes.", (54.3,), ["24"], ("24 Passes FK",)),  # written as a count
    ("24 Erzincan.", (54.3,), ["24"], ("24 Erzincanspor",)),
    ("Spor 24 Erzincan.", (54.3,), ["24"], ("Spor 24 Erzincan",)),
    ("12345 Erzincanspor.", (54.3,), ["12345"], ("12345 Erzincanspor",)),
    # Any other number of a name reads like a count, so it needs a source like a count.
    ("The PPDA of Kartal SK was 5.", (9.8,), ["5"], ("PPDA of Kartal SK was 5",)),
    ("Kartal SK scored 7 goals.", (2,), ["7"], ("Kartal SK scored 7 goals",)),
    ("Emre Demir 10 şut çekti.", (4,), ["10"], ("Emre Demir 10",)),  # a shirt number
    ("Kartal 2 had 54.3 %.", (54.3,), ["2"], ("Kartal 2",)),
    ("He won 14 of his 1v1 duels.", (14,), ["1"], ("1v1 duels",)),
    ("They scored 5 goals.", (2,), ["5"], ("5 goals for Kartal",)),  # not written as a name
    ("They had 5 of them.", (2,), ["5"], ("5 of them",)),
    ("xG-5", (2,), ["5"], ("xG-5",)),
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
    ("PPDA: 5", (54.3,), ["5"], ("PPDA: 5",)),
    ("PPDA=5", (54.3,), ["5"], ("PPDA=5",)),
    ("A 1 B 2 C 3", (54.3,), ["1", "2", "3"], ("A 1 B 2 C 3",)),
    # A name is a text, not a pattern: these would match any word in front of the year.
    ("Rank 1923.", (54.3,), ["1923"], (r"\w+ 1923",)),
    ("Rank 1923.", (54.3,), ["1923"], ("x|.* 1923",)),
    ("24 Passes.", (54.3,), ["24"], (r"24 Pass\w+",)),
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


@pytest.mark.parametrize(
    ("field", "text", "answer"),
    [
        ("unit", "per 90 min", "He played 90 minutes."),
        ("unit", "of 5", "Kartal SK had a PPDA of 5."),
        ("unit", "U19", "The U19 had a PPDA of 9.8."),
        ("name", "xG per 90", "He played 90 minutes, xG per 90."),
        ("name", "PPDA of 1923", "A PPDA of 1923."),
        ("name", "Shots of the U19", "The U19 had 9.8."),
    ],
)
def test_as04_only_team_and_player_names_may_be_repeated_with_their_digits(
    field: str, text: str, answer: str
) -> None:
    output = data(stat("ppda", 9.8, **{field: text}))

    assert not check_grounding(answer, [output]).grounded


def test_as03_a_player_name_may_be_repeated_with_its_digits() -> None:
    output = data(stat("minutes", 67, player="Emre U19"))

    assert check_grounding("Emre U19 played 67 minutes.", [output]).grounded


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


@pytest.mark.parametrize(
    "answer",
    [
        " ".join(f"{n}.{n}" for n in range(4_000)),
        "7" * 20_000,
        "7\u200b" * 20_000,
        "7-" * 10_000,
        "7 - " * 5_000,
        "7'" * 10_000,
        "1-1-" + "7" * 20_000 + ".5",
        "," * 20_000,
        "Kartal " * 3_000 + "1923",
        " " * 20_000 + "%",
    ],
    ids=lambda answer: ascii(answer[:12]),
)
def test_as04_a_very_long_answer_is_checked_without_delay(answer: str) -> None:
    # The check runs between two requests of other users: nobody is served meanwhile.
    outputs = results(9.8, names=("Kartal 1923",))
    started = time.process_time()

    check_grounding(answer, outputs)

    assert time.process_time() - started < 0.5  # about 0.02 s; a quadratic check needs seconds


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("  The PPDA was 9.8.\n", "The PPDA was 9.8."),
        ("The PPDA was 9\u200b.8.", "The PPDA was 9.8."),  # a zero-width space
        ("He made \u202e31\u202c passes.", "He made 31 passes."),  # a right-to-left override
        ("soft\u00adhyphen", "softhyphen"),
        ("Yıldız FK'nın şutu", "Yıldız FK'nın şutu"),  # Turkish letters stay as they are
        ("s\u0327ut", "\u015fut"),  # a letter and its mark become one character
        ("s\u200b\u0327ut", "\u015fut"),
        ("First line.\r\n\tSecond line.", "First line.\n\tSecond line."),
        ("A PPDA of 9.8\x00\x1b[31m", "A PPDA of 9.8[31m"),  # control characters
        ("A PPDA of 9.8 \ud83d", "A PPDA of 9.8"),  # half of a character: not valid text
        ("1\ufe0f\u20e34 shots", "14 shots"),  # a mark on a digit
        ("9.8\u0488 passes", "9.8 passes"),
        ("The PPDA\ua8e5 was 9.8", "The PPDA was 9.8"),  # a small digit above a letter
        ("The PPDA\U00011366 was 9.8", "The PPDA was 9.8"),
        ("\U0001ccf5 shots", "shots"),  # not a character of this Unicode version
    ],
)
def test_as03_the_answer_is_shown_without_invisible_characters(text: str, shown: str) -> None:
    # What the user reads is what was checked: a hidden character cannot change a number.
    assert presentable(text) == shown
