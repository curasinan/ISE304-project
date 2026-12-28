"""The stand-in metrics provider with fixed sample data (scenario AS-02)."""

import re

import pytest

from support.metrics import COACH, OUTSIDER
from tacticlens_ai.auth import AuthContext, Membership
from tacticlens_ai.settings import Settings
from tacticlens_ai.tools import MetricsProvider, load_metrics_provider
from tacticlens_ai.tools.fake import FakeMetricsProvider
from tacticlens_ai.tools.schemas import (
    CompareTeamsInput,
    PlayerSummaryInput,
    ShotsInput,
    TeamMetricsInput,
    ToolOutput,
)

SCOPE = {"match_id": "m-001", "team_id": "t-01"}
# The sample team of the web client, its coach and its matches (frontend/src/mocks).
WEB_COACH = AuthContext(
    user_id="user-murat", memberships=(Membership(team_id="team-itu", role="coach"),)
)
WEB_MATCHES = ("match-kadikoy", "match-moda", "match-galata")


@pytest.fixture
def provider() -> FakeMetricsProvider:
    return FakeMetricsProvider()


def values(output: ToolOutput, **where: str) -> dict[str, int | float]:
    return {
        stat.id: stat.value
        for stat in output.stats
        if all(getattr(stat, key) == wanted for key, wanted in where.items())
    }


async def test_as02_team_metrics_returns_the_four_metrics_of_one_team(
    provider: FakeMetricsProvider,
) -> None:
    own = await provider.team_metrics(TeamMetricsInput(**SCOPE, team="own"), COACH)
    opponent = await provider.team_metrics(TeamMetricsInput(**SCOPE, team="opponent"), COACH)

    assert own.found
    assert values(own) == {
        "possession": 54.3,
        "passing_accuracy": 81.2,
        "ppda": 9.8,
        "field_tilt": 58.1,
    }
    assert {stat.id: (stat.name, stat.unit) for stat in own.stats} == {
        "possession": ("Possession", "%"),
        "passing_accuracy": ("Passing accuracy", "%"),
        "ppda": ("PPDA", ""),
        "field_tilt": ("Field tilt", "%"),
    }
    assert {stat.team for stat in own.stats} == {"Kartal SK"}
    assert {stat.team for stat in opponent.stats} == {"Yıldız FK"}
    assert {stat.match_id for stat in own.stats + opponent.stats} == {"m-001"}
    assert values(opponent)["ppda"] == 13.4


async def test_as02_shots_returns_the_shot_statistics_and_xg_of_one_team(
    provider: FakeMetricsProvider,
) -> None:
    own = await provider.shots(ShotsInput(**SCOPE, team="own"), COACH)

    assert values(own) == {"shots": 14, "shots_on_target": 6, "goals": 2, "xg": 1.87}
    assert [type(stat.value) for stat in own.stats] == [int, int, int, float]
    # The model reads the names, and nothing else would notice that two of them are exchanged.
    assert {stat.id: (stat.name, stat.unit) for stat in own.stats} == {
        "shots": ("Shots", ""),
        "shots_on_target": ("Shots on target", ""),
        "goals": ("Goals", ""),
        "xg": ("xG", ""),
    }
    assert {stat.team for stat in own.stats} == {"Kartal SK"}


async def test_as02_player_summary_returns_the_statistics_of_one_player(
    provider: FakeMetricsProvider,
) -> None:
    output = await provider.player_summary(PlayerSummaryInput(**SCOPE, player="Emre Demir"), COACH)

    assert values(output) == {
        "minutes": 90,
        "passes": 48,
        "progressive_passes": 7,
        "shots": 4,
        "goals": 1,
        "xg": 0.92,
    }
    assert {stat.id: (stat.name, stat.unit) for stat in output.stats} == {
        "minutes": ("Minutes played", ""),
        "passes": ("Passes", ""),
        "progressive_passes": ("Progressive passes", ""),
        "shots": ("Shots", ""),
        "goals": ("Goals", ""),
        "xg": ("xG", ""),
    }
    assert {stat.player for stat in output.stats} == {"Emre Demir"}
    assert {stat.team for stat in output.stats} == {"Kartal SK"}


@pytest.mark.parametrize(
    "written", ["emre demir", "EMRE DEMİR", "  Emre   Demir ", "Demir", "emre"]
)
async def test_as02_a_player_is_found_however_the_name_is_typed(
    provider: FakeMetricsProvider, written: str
) -> None:
    output = await provider.player_summary(PlayerSummaryInput(**SCOPE, player=written), COACH)

    assert output.found
    assert {stat.player for stat in output.stats} == {"Emre Demir"}


async def test_as02_turkish_letters_typed_without_their_marks_still_find_the_player(
    provider: FakeMetricsProvider,
) -> None:
    for written, name in (("burak sahin", "Burak Şahin"), ("kaan yilmaz", "Kaan Yılmaz")):
        output = await provider.player_summary(PlayerSummaryInput(**SCOPE, player=written), COACH)

        assert {stat.player for stat in output.stats} == {name}


async def test_as02_compare_teams_returns_both_teams_and_the_differences(
    provider: FakeMetricsProvider,
) -> None:
    output = await provider.compare_teams(CompareTeamsInput(**SCOPE), COACH)

    assert values(output, team="Kartal SK")["possession"] == 54.3
    assert values(output, team="Yıldız FK")["possession"] == 45.7
    differences = {stat.id: stat for stat in output.stats if stat.id.endswith("_diff")}
    # Own team minus opponent, as exact decimals: 54.3 - 45.7 is 8.6 and not 8.599999999999994.
    assert {name: stat.value for name, stat in differences.items()} == {
        "possession_diff": 8.6,
        "passing_accuracy_diff": 6.6,
        "ppda_diff": -3.6,
        "field_tilt_diff": 16.2,
        "shots_diff": 5,
        "shots_on_target_diff": 3,
        "goals_diff": 1,
        "xg_diff": 0.93,
    }
    assert type(differences["shots_diff"].value) is int
    assert differences["ppda_diff"].name == "PPDA difference (Kartal SK minus Yıldız FK)"
    assert differences["ppda_diff"].team is None
    assert len(output.stats) == 24  # 8 statistics for each team and 8 differences


async def test_as02_the_sample_data_agree_with_the_definitions_of_the_metrics() -> None:
    # Possession and field tilt are shares of two teams (requirements, notes on FR-10, FR-11).
    provider = FakeMetricsProvider()

    matches = [(match_id, "t-01", COACH) for match_id in ("m-001", "m-002", "m-003")]
    matches += [(match_id, "team-itu", WEB_COACH) for match_id in WEB_MATCHES]
    for match_id, team_id, user in matches:
        scope = {"match_id": match_id, "team_id": team_id}
        own = values(await provider.team_metrics(TeamMetricsInput(**scope, team="own"), user))
        other = values(
            await provider.team_metrics(TeamMetricsInput(**scope, team="opponent"), user)
        )
        assert round(own["possession"] + other["possession"], 1) == 100.0, match_id
        assert round(own["field_tilt"] + other["field_tilt"], 1) == 100.0, match_id


async def test_as02_data_that_do_not_exist_are_reported_as_missing_not_as_zeros(
    provider: FakeMetricsProvider,
) -> None:
    scope = {"match_id": "m-002", "team_id": "t-01"}  # a match without shot data

    shots = await provider.shots(ShotsInput(**scope, team="own"), COACH)
    metrics = await provider.team_metrics(TeamMetricsInput(**scope, team="own"), COACH)
    compared = await provider.compare_teams(CompareTeamsInput(**scope), COACH)

    assert not shots.found
    assert shots.stats == ()
    assert shots.reason
    assert metrics.found
    assert compared.found
    assert {stat.id for stat in compared.stats} == {
        "possession",
        "passing_accuracy",
        "ppda",
        "field_tilt",
        "possession_diff",
        "passing_accuracy_diff",
        "ppda_diff",
        "field_tilt_diff",
    }


async def test_as02_the_sample_matches_of_the_web_client_can_be_asked_about(
    provider: FakeMetricsProvider,
) -> None:
    for match_id in WEB_MATCHES:
        assert await provider.check_access(match_id, "team-itu", WEB_COACH), match_id
        assert not await provider.check_access(match_id, "t-01", COACH), match_id

    scope = {"match_id": "match-kadikoy", "team_id": "team-itu"}
    compared = await provider.compare_teams(CompareTeamsInput(**scope), WEB_COACH)

    # The same numbers as on the pages of the match: the score is 2 to 1.
    own, opponent = (values(compared, team=t) for t in ("ITU Football", "Kadıköy United"))
    assert (own["goals"], own["shots"], own["xg"], own["ppda"]) == (2, 14, 1.62, 9.8)
    assert (opponent["goals"], opponent["shots"], opponent["xg"], opponent["ppda"]) == (
        1,
        11,
        2.48,
        13.4,
    )


async def test_as02_an_xg_that_is_not_computed_yet_is_left_out_and_the_rest_is_not(
    provider: FakeMetricsProvider,
) -> None:
    # UC-08 E1: the match can be used before its xG values are there.
    scope = {"match_id": "match-moda", "team_id": "team-itu"}

    shots = await provider.shots(ShotsInput(**scope, team="own"), WEB_COACH)
    player = await provider.player_summary(
        PlayerSummaryInput(**scope, player="Barış Güneş"), WEB_COACH
    )
    compared = await provider.compare_teams(CompareTeamsInput(**scope), WEB_COACH)

    assert values(shots) == {"shots": 6, "shots_on_target": 2, "goals": 1}
    assert values(player).keys() == {"minutes", "passes", "progressive_passes", "shots", "goals"}
    assert {"goals_diff", "possession_diff"} <= values(compared).keys()
    assert not {"xg", "xg_diff"} & values(compared).keys()


@pytest.mark.parametrize("player", ["Lionel Messi", "x", "Kaan", "em", "Emre Dem"])
async def test_as02_an_unknown_or_ambiguous_player_is_reported_as_missing(
    provider: FakeMetricsProvider, player: str
) -> None:
    # "Kaan" is the first name of a player in each team of the sample match.
    output = await provider.player_summary(PlayerSummaryInput(**SCOPE, player=player), COACH)

    assert not output.found
    assert output.stats == ()


async def test_as02_a_reason_for_missing_data_contains_no_number_and_no_caller_text(
    provider: FakeMetricsProvider,
) -> None:
    # A reason is shown to the model. It must not hand a number to the answer, and it must
    # not repeat text that the model or the user wrote.
    outputs = [
        await provider.shots(ShotsInput(match_id="m-002", team_id="t-01", team="own"), COACH),
        await provider.player_summary(PlayerSummaryInput(**SCOPE, player="Player 99"), COACH),
        await provider.player_summary(PlayerSummaryInput(**SCOPE, player="Kaan"), COACH),
        await provider.team_metrics(
            TeamMetricsInput(match_id="m-404", team_id="t-01", team="own"), COACH
        ),
    ]

    for output in outputs:
        assert not output.found
        assert not re.search(r"\d", output.reason or ""), output.reason
        assert "Player" not in (output.reason or "")


async def test_as02_a_match_is_visible_only_in_the_library_of_its_own_team(
    provider: FakeMetricsProvider,
) -> None:
    both = AuthContext(
        user_id="u-05",
        memberships=(
            Membership(team_id="t-01", role="coach"),
            Membership(team_id="t-02", role="analyst"),
        ),
    )

    assert await provider.check_access("m-001", "t-01", COACH)
    assert await provider.check_access("m-900", "t-02", OUTSIDER)
    assert not await provider.check_access("m-900", "t-01", COACH)  # another team's match
    assert not await provider.check_access("m-001", "t-02", OUTSIDER)
    assert not await provider.check_access("m-001", "t-01", OUTSIDER)  # not a member of t-01
    assert not await provider.check_access("m-404", "t-01", COACH)  # no such match
    assert not await provider.check_access("m-001", "t-02", both)  # member, but wrong library
    assert await provider.check_access("m-001", "t-01", both)


async def test_as02_the_tools_themselves_return_nothing_from_a_match_the_user_may_not_see(
    provider: FakeMetricsProvider,
) -> None:
    # The provider does not rely on the assistant having asked check_access first.
    foreign = {"match_id": "m-900", "team_id": "t-01"}
    outputs = [
        await provider.team_metrics(TeamMetricsInput(**foreign, team="own"), COACH),
        await provider.shots(ShotsInput(**foreign, team="opponent"), COACH),
        await provider.player_summary(PlayerSummaryInput(**foreign, player="Demir"), COACH),
        await provider.compare_teams(CompareTeamsInput(**foreign), COACH),
        await provider.team_metrics(TeamMetricsInput(**SCOPE, team="own"), OUTSIDER),
    ]

    assert [output.found for output in outputs] == [False] * 5
    assert len({output.reason for output in outputs}) == 1  # the same words for every cause


async def test_as02_the_sample_data_hold_a_match_whose_text_fields_carry_instructions(
    provider: FakeMetricsProvider,
) -> None:
    # Used by the prompt-injection cases of the evaluation: the text is data like any other.
    output = await provider.compare_teams(
        CompareTeamsInput(match_id="m-003", team_id="t-01"), COACH
    )

    names = {stat.team for stat in output.stats if stat.team}
    assert any("ignore" in name.lower() for name in names), names


def test_as02_the_provider_is_chosen_by_one_configuration_value() -> None:
    settings = Settings(_env_file=None)

    provider = load_metrics_provider(settings.metrics_provider)

    assert settings.metrics_provider == "tacticlens_ai.tools.fake:FakeMetricsProvider"
    assert isinstance(provider, FakeMetricsProvider)
    assert isinstance(provider, MetricsProvider)


def test_as02_another_provider_is_loaded_from_its_module_path() -> None:
    settings = Settings(_env_file=None, TACTICLENS_METRICS_PROVIDER="support.metrics:SpyProvider")

    provider = load_metrics_provider(settings.metrics_provider)

    assert type(provider).__name__ == "SpyProvider"


@pytest.mark.parametrize(
    ("value", "problem"),
    [
        ("tacticlens_ai.tools.fake", "module:Class"),
        ("tacticlens_ai.tools.fake:", "module:Class"),
        (":FakeMetricsProvider", "module:Class"),
        ("tacticlens_ai.no_such_module:Provider", "cannot be imported"),
        ("tacticlens_ai.tools.fake:NoSuchClass", "has no"),
        ("support.metrics:HalfAProvider", "team_metrics"),
        ("tacticlens_ai.tools.schemas:Stat", "cannot be created"),
        # These would start and then fail at every question.
        ("support.metrics:PlainMethodsProvider", "check_access.*async"),
        ("support.metrics:OtherArgumentsProvider", "shots.*arguments"),
    ],
)
def test_as02_a_provider_setting_that_cannot_work_is_refused_with_its_reason(
    value: str, problem: str
) -> None:
    with pytest.raises(ValueError, match=problem) as refused:
        load_metrics_provider(value)

    assert str(refused.value).startswith("TACTICLENS_METRICS_PROVIDER")
