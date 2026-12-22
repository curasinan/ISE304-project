"""The typed input and output of the metric tools (FR-23; scenarios AS-01, AS-02)."""

import json
import math

import pytest
from pydantic import ValidationError
from tacticlens_ai.tools.schemas import (
    CompareTeamsInput,
    PlayerSummaryInput,
    ShotsInput,
    Stat,
    TeamMetricsInput,
    ToolOutput,
)

SCOPE = {"match_id": "m-001", "team_id": "t-01"}


def make_stat(value: object, **changes: object) -> Stat:
    values: dict = {"id": "shots", "name": "Shots", "value": value, "match_id": "m-001"}
    values.update(changes)
    return Stat(**values)


def test_as02_a_count_stays_an_integer_and_a_measured_value_keeps_its_decimals() -> None:
    shots = make_stat(12)
    possession = make_stat(54.3, id="possession", name="Possession", unit="%")
    whole = make_stat(12.0, id="xg", name="xG")

    assert type(shots.value) is int
    assert type(possession.value) is float
    assert type(whole.value) is float
    assert json.loads(shots.model_dump_json())["value"] == 12
    assert '"value":12,' in shots.model_dump_json()  # 12, never 12.0
    assert '"value":54.3,' in possession.model_dump_json()


@pytest.mark.parametrize(
    "value", [True, False, "12", "54.3", None, math.nan, math.inf, -math.inf, [12], {"v": 1}]
)
def test_as02_a_statistic_value_has_to_be_a_finite_number(value: object) -> None:
    with pytest.raises(ValidationError):
        make_stat(value)


@pytest.mark.parametrize(
    "changes",
    [{"id": ""}, {"name": ""}, {"match_id": ""}, {"surprise": 1}, {"unit": None}, {"team": 7}],
)
def test_as02_a_statistic_needs_its_identifier_name_and_match(changes: dict) -> None:
    with pytest.raises(ValidationError):
        make_stat(12, **changes)


def test_as02_an_output_with_data_carries_statistics_and_no_reason() -> None:
    output = ToolOutput(found=True, stats=[make_stat(12)])

    assert output.reason is None
    assert output.stats == (make_stat(12),)


def test_as02_an_output_without_data_carries_a_reason_and_no_statistics() -> None:
    output = ToolOutput(found=False, reason="No shot data for this match.")

    assert output.stats == ()
    assert output.reason == "No shot data for this match."


@pytest.mark.parametrize(
    "fields",
    [
        {"found": True},  # data promised, none given
        {"found": True, "stats": []},
        {
            "found": True,
            "stats": [{"id": "s", "name": "S", "value": 1, "match_id": "m"}],
            "reason": "x",
        },
        {"found": False},  # no reason
        {"found": False, "reason": ""},
        {"found": False, "reason": "   "},
        {
            "found": False,
            "reason": "none",
            "stats": [{"id": "s", "name": "S", "value": 0, "match_id": "m"}],
        },
        {"found": "yes", "reason": "x"},
        {"found": False, "reason": "x", "extra": 1},
    ],
)
def test_as02_an_output_that_contradicts_itself_is_refused(fields: dict) -> None:
    # "No data" is never a list of zeros and never an empty success (FR-26, UC-11 A2).
    with pytest.raises(ValidationError):
        ToolOutput.model_validate(fields)


def test_as02_statistics_and_outputs_cannot_be_changed_after_they_were_built() -> None:
    shots = make_stat(12)
    output = ToolOutput(found=True, stats=[shots])

    with pytest.raises(ValidationError):
        shots.value = 99  # type: ignore[misc]
    with pytest.raises(ValidationError):
        output.found = False  # type: ignore[misc]
    assert isinstance(output.stats, tuple)


@pytest.mark.parametrize(
    ("schema", "fields"),
    [
        (TeamMetricsInput, {"team": "own"}),
        (TeamMetricsInput, {"team": "opponent"}),
        (ShotsInput, {"team": "own"}),
        (PlayerSummaryInput, {"player": "Emre Demir"}),
        (CompareTeamsInput, {}),
    ],
)
def test_as02_every_tool_input_names_the_match_and_the_team_library(
    schema: type, fields: dict
) -> None:
    args = schema(**SCOPE, **fields)

    assert args.match_id == "m-001"
    assert args.team_id == "t-01"
    for missing in ("match_id", "team_id"):
        incomplete = {**SCOPE, **fields}
        del incomplete[missing]
        with pytest.raises(ValidationError):
            schema(**incomplete)


@pytest.mark.parametrize(
    ("schema", "fields"),
    [
        (TeamMetricsInput, {}),  # which team?
        (TeamMetricsInput, {"team": "home"}),
        (TeamMetricsInput, {"team": "Kartal SK"}),
        (TeamMetricsInput, {"team": "own", "period": "second half"}),
        (ShotsInput, {"team": ""}),
        (ShotsInput, {"team": ["own"]}),
        (PlayerSummaryInput, {}),
        (PlayerSummaryInput, {"player": ""}),
        (PlayerSummaryInput, {"player": "   "}),
        (PlayerSummaryInput, {"player": "x" * 81}),
        (PlayerSummaryInput, {"player": 10}),
        (CompareTeamsInput, {"team": "own"}),
        (CompareTeamsInput, {"match_id": ""}),
        (CompareTeamsInput, {"team_id": ""}),
    ],
)
def test_as01_a_tool_input_that_does_not_fit_its_schema_is_refused(
    schema: type, fields: dict
) -> None:
    with pytest.raises(ValidationError):
        schema(**{**SCOPE, **fields})
