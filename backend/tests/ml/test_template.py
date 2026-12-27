import json

import pytest

from tacticlens_ml import template
from tacticlens_ml.metrics import match_metrics
from tacticlens_ml.template import MatchInfo, UploadError, read_upload

INFO = MatchInfo(match_id="1", home="Home FC", away="Away FC")
HEADER = "type,period,seconds,team,player,x,y,completed,shot_outcome"


def read_csv(*rows, header=HEADER, info=INFO):
    return read_upload("\n".join((header, *rows)).encode(), "match.csv", info)


def issues(call):
    with pytest.raises(UploadError) as error:
        call()
    return [(i.row, i.field) for i in error.value.issues], str(error.value)


def test_the_templates_are_valid_and_equal():
    from_csv = read_upload(template.template_csv().encode(), "t.csv", INFO)
    from_json = read_upload(template.template_json().encode(), "T.JSON", INFO)
    assert len(from_csv.events) == 4

    def content(match):
        return [e.model_dump(exclude={"event_id"}) for e in match.events]

    assert content(from_csv) == content(from_json)


def test_minutes_come_from_substitutions():
    match = read_upload(template.template_csv().encode(), "t.csv", INFO)
    minutes = {p.name: p.minutes for p in match_metrics(match).players}
    # The first half ends with its last event (31.8 s), the second with the substitution at 900 s.
    assert minutes["Player 9"] == minutes["Player 10"] == pytest.approx(931.8 / 60)
    assert minutes["Player 18"] == 0


def test_minutes_are_unknown_without_substitutions():
    match = read_csv("tackle,1,3,Home FC,Ann,5,5,,")
    assert match.players[0].seconds_played is None


def test_file_with_semicolons_and_decimal_commas():
    match = read_csv("pass;1;3,5;Home FC;Ann;52,5;34;true;", "", header="\ufeff" + HEADER.replace(",", ";"))
    assert (match.events[0].seconds, match.events[0].x) == (3.5, 52.5)


@pytest.mark.parametrize(
    ("row", "field", "message"),
    [
        ("goal,1,3,Home FC,Ann,5,5,,", "type", "'goal' is not allowed"),
        (",1,3,Home FC,Ann,5,5,,", "type", "must not be empty"),
        ("tackle,6,3,Home FC,Ann,5,5,,", "period", "must be 1, 2"),
        ("tackle,,3,Home FC,Ann,5,5,,", "period", "must be 1, 2"),
        ("tackle,1,x,Home FC,Ann,5,5,,", "seconds", "'x' is not a number"),
        ("tackle,1,,Home FC,Ann,5,5,,", "seconds", "must not be empty"),
        ("tackle,1,3,Home FC,Ann,105.1,5,,", "x", "outside 0 to 105"),
        ("tackle,1,3,Home FC,Ann,nan,5,,", "x", "outside 0 to 105"),
        ("tackle,1,3,Home FC,Ann,5,-1,,", "y", "outside 0 to 68"),
        ("tackle,1,3,Home FC,Ann,5,,,", "y", "must not be empty"),
        ("tackle,1,3,Third FC,Ann,5,5,,", "team", "not a team of this match"),
        ("tackle,1,3,,Ann,5,5,,", "team", "must not be empty"),
        ("pass,1,3,Home FC,Ann,5,5,,", "completed", "must not be empty for a pass"),
        ("pass,1,3,Home FC,Ann,5,5,maybe,", "completed", "not true or false"),
        ("shot,1,3,Home FC,Ann,5,5,,", "shot_outcome", "must not be empty for a shot"),
        ("substitution,1,3,Home FC,Ann,,,,", "related_player", "coming on"),
        (f"tackle,1,3,Home FC,{'a' * 101},5,5,,", "player", "longer than 100"),
    ],
)
def test_the_error_names_the_row_and_the_field(row, field, message):
    places, text = issues(lambda: read_csv("tackle,1,3,Home FC,Ann,5,5,,", row))
    assert places == [(3, field)]
    assert message in text
    assert f"row 3, field '{field}'" in text


def test_all_problems_are_reported_up_to_the_limit():
    places, _ = issues(lambda: read_csv("goal,1,x,Home FC,Ann,5,5,,", "tackle,1,3,Home FC,Ann,200,5,,"))
    assert places == [(2, "type"), (2, "seconds"), (3, "x")]
    places, _ = issues(lambda: read_csv(*["goal,1,x,Home FC,Ann,5,5,,"] * 200))
    assert len(places) == template.MAX_ISSUES


def test_columns_are_checked():
    places, text = issues(lambda: read_csv(header="type,period,seconds,team,player,x,extra,x"))
    assert places == [(1, "y"), (1, "extra"), (1, "x")]
    assert "required column is missing" in text


def test_row_with_the_wrong_number_of_cells():
    places, _ = issues(lambda: read_csv("tackle,1,3"))
    assert places == [(2, None)]


@pytest.mark.parametrize(
    ("data", "name", "message"),
    [
        (b"", "a.csv", "empty"),
        (b"\xff\xfe\x00", "a.csv", "not UTF-8"),
        (b"x", "a.xlsx", "only .csv and .json"),
        (b"{", "a.json", "not valid JSON"),
        (b"[" * 200_000, "a.json", "not valid JSON"),
        (b"{}", "a.json", "expected a list of events"),
        (b"[1]", "a.json", "must be an object"),
        (b"[]", "a.json", "no events"),
        (b'[{"colour": 1}]', "a.json", "row 1, field 'colour': unknown field"),
        (b'[{"type": "tackle"}]', "a.json", "row 1, field 'period': required field is missing"),
        ((HEADER + '\n"open').encode(), "a.csv", "not a valid CSV"),
    ],
)
def test_unreadable_files(data, name, message):
    assert message in issues(lambda: read_upload(data, name, INFO))[1]


def test_json_types_are_checked():
    event = {
        "type": "tackle",
        "period": 1,
        "seconds": True,
        "team": "Home FC",
        "player": ["a"],
        "x": 10**400,
        "y": 1,
    }
    data = json.dumps([event]).encode()
    places, _ = issues(lambda: read_upload(data, "a.json", INFO))
    assert places == [(1, "player"), (1, "seconds"), (1, "x")]


def test_size_limit(monkeypatch):
    assert template.MAX_BYTES == 50 * 1024 * 1024
    monkeypatch.setattr(template, "MAX_BYTES", 10)
    assert "larger than" in issues(lambda: read_csv())[1]


def test_team_names_must_differ():
    info = MatchInfo(match_id="1", home="Same", away="Same")
    assert "same name" in issues(lambda: read_csv(info=info))[1]
