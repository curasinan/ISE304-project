"""Gateway: the price table and the configuration it comes from (GW-13)."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from support.gateway_factory import config_data
from tacticlens_ai.gateway import GatewayConfig, load_gateway_config
from tacticlens_ai.gateway.cost import cost_micro_usd, estimate_tokens

REPOSITORY_CONFIG = Path(__file__).parents[2] / "config" / "models.toml"


def model(alias: str):
    return GatewayConfig.model_validate(config_data()).models[alias]


def test_gw13_cost_is_tokens_times_the_price_per_million_tokens() -> None:
    assert cost_micro_usd(model("primary"), input_tokens=100, output_tokens=50) == 700
    assert cost_micro_usd(model("primary"), input_tokens=1_000_000, output_tokens=0) == 2_000_000
    assert cost_micro_usd(model("primary"), input_tokens=0, output_tokens=1_000_000) == 10_000_000
    assert cost_micro_usd(model("primary"), input_tokens=0, output_tokens=0) == 0


def test_gw13_a_part_of_a_millionth_of_a_dollar_is_rounded_up() -> None:
    assert cost_micro_usd(model("cheap"), input_tokens=1, output_tokens=0) == 1  # 0.1
    assert cost_micro_usd(model("cheap"), input_tokens=11, output_tokens=0) == 2  # 1.1
    assert cost_micro_usd(model("cheap"), input_tokens=10, output_tokens=0) == 1  # exactly 1
    assert cost_micro_usd(model("cheap"), input_tokens=3, output_tokens=1) == 1  # 0.3 + 0.5


def test_gw13_a_long_prompt_is_charged_at_the_higher_rates() -> None:
    at_the_threshold = cost_micro_usd(model("cheap"), input_tokens=100_000, output_tokens=10)
    above_it = cost_micro_usd(model("cheap"), input_tokens=100_001, output_tokens=10)

    assert at_the_threshold == 10_005  # 100000 x 0.10 + 10 x 0.50
    assert above_it == 50_026  # 100001 x 0.50 + 10 x 2.50 = 50025.5, rounded up


def test_gw13_the_local_model_costs_nothing() -> None:
    assert cost_micro_usd(model("local"), input_tokens=5000, output_tokens=5000) == 0


def test_gw13_token_counts_cannot_be_negative() -> None:
    with pytest.raises(ValueError, match="negative"):
        cost_micro_usd(model("primary"), input_tokens=-1, output_tokens=0)


def test_gw13_the_token_estimate_is_one_token_per_three_characters_rounded_up() -> None:
    assert [estimate_tokens(n) for n in (0, 1, 3, 4, 32)] == [0, 1, 1, 2, 11]


def test_gw13_prices_are_exact_decimals_and_not_binary_fractions() -> None:
    data = config_data()
    data["models"]["primary"]["input_usd_per_mtok"] = 2.0  # a TOML float instead of a string

    with pytest.raises(ValidationError, match="string"):
        GatewayConfig.model_validate(data)


@pytest.mark.parametrize("field", ["input_usd_per_mtok", "output_usd_per_mtok"])
def test_gw13_a_model_without_a_price_is_refused_when_the_configuration_is_loaded(
    field: str,
) -> None:
    data = config_data()
    del data["models"]["primary"][field]

    with pytest.raises(ValidationError, match=field):
        GatewayConfig.model_validate(data)


def test_gw13_a_price_of_zero_has_to_be_declared_on_purpose() -> None:
    data = config_data()
    data["models"]["primary"]["output_usd_per_mtok"] = "0"

    with pytest.raises(ValidationError, match="free"):
        GatewayConfig.model_validate(data)


def test_gw13_a_model_declared_free_cannot_carry_a_price() -> None:
    data = config_data()
    data["models"]["local"]["input_usd_per_mtok"] = "0.10"

    with pytest.raises(ValidationError, match="free"):
        GatewayConfig.model_validate(data)


def test_gw13_a_negative_price_is_refused() -> None:
    data = config_data()
    data["models"]["primary"]["input_usd_per_mtok"] = "-2.00"

    with pytest.raises(ValidationError):
        GatewayConfig.model_validate(data)


def test_gw13_a_long_prompt_threshold_needs_both_long_prompt_prices() -> None:
    data = config_data()
    del data["models"]["cheap"]["long_output_usd_per_mtok"]

    with pytest.raises(ValidationError, match="long"):
        GatewayConfig.model_validate(data)


def test_gw13_a_fallback_has_to_name_another_configured_model() -> None:
    unknown = config_data()
    unknown["models"]["primary"]["fallback"] = "nowhere"
    itself = config_data()
    itself["models"]["primary"]["fallback"] = "primary"

    with pytest.raises(ValidationError, match="nowhere"):
        GatewayConfig.model_validate(unknown)
    with pytest.raises(ValidationError, match="itself"):
        GatewayConfig.model_validate(itself)


def test_gw13_every_purpose_needs_an_estimate_for_the_admission_check() -> None:
    data = config_data()
    del data["quota"]["request_estimate_tokens"]["report"]

    with pytest.raises(ValidationError, match="report"):
        GatewayConfig.model_validate(data)


def test_gw13_a_misspelled_setting_is_refused_and_not_silently_ignored() -> None:
    data = config_data()
    data["models"]["primary"]["max_retrys"] = 5

    with pytest.raises(ValidationError, match="max_retrys"):
        GatewayConfig.model_validate(data)


def test_gw13_there_must_be_a_wait_for_every_retry() -> None:
    data = config_data()
    data["retry"]["backoff_seconds"] = [0.5]  # but the models are retried twice

    with pytest.raises(ValidationError, match="backoff"):
        GatewayConfig.model_validate(data)


def test_gw13_the_repository_configuration_names_the_models_and_prices_of_the_project() -> None:
    config = load_gateway_config(REPOSITORY_CONFIG)

    primary, cheap, local = (config.models[a] for a in ("primary", "cheap", "local"))
    assert primary.litellm_model == "anthropic/claude-sonnet-5-6"
    assert cheap.litellm_model == "anthropic/claude-haiku-5-5"
    assert local.litellm_model == "ollama_chat/llama3.1:8b"
    assert (primary.fallback, cheap.fallback, local.fallback) == ("local", "local", None)
    # Published prices in US dollars per million tokens, checked on 2026-12-22.
    assert cost_micro_usd(primary, input_tokens=1_000_000, output_tokens=1_000_000) == 12_000_000
    assert cost_micro_usd(cheap, input_tokens=100_000, output_tokens=1_000_000) == 510_000
    assert cost_micro_usd(cheap, input_tokens=1_000_000, output_tokens=1_000_000) == 3_000_000
    assert cost_micro_usd(local, input_tokens=1_000_000, output_tokens=1_000_000) == 0
    assert primary.api_base == "https://api.anthropic.com"
    assert "evaluation" in config.fallback.disabled_for_purposes


def test_gw13_the_repository_configuration_stays_inside_the_monthly_budget() -> None:
    config = load_gateway_config(REPOSITORY_CONFIG)

    # NFR-14: at most 100 US dollars per month for the whole system, evaluation included.
    assert config.quota.system_monthly_micro_usd <= 100_000_000
    assert config.quota.default_team_monthly_micro_usd <= config.quota.system_monthly_micro_usd
    for alias in ("primary", "cheap"):
        assert config.models[alias].timeout_seconds <= 120
        assert config.models[alias].max_retries <= 3


def test_gw13_a_missing_configuration_file_is_reported_with_its_path(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match=r"models\.toml"):
        load_gateway_config(tmp_path / "models.toml")


def test_gw13_money_has_at_most_six_decimal_places() -> None:
    data = config_data()
    data["quota"]["default_team_monthly_usd"] = "0.0000001"  # a tenth of a micro-USD

    with pytest.raises(ValidationError, match="six decimal"):
        GatewayConfig.model_validate(data)


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "two", ""])
def test_gw13_a_price_has_to_be_a_finite_number(value: str) -> None:
    data = config_data()
    data["models"]["primary"]["input_usd_per_mtok"] = value

    with pytest.raises(ValidationError):
        GatewayConfig.model_validate(data)


def test_gw13_long_prompt_prices_need_a_threshold() -> None:
    data = config_data()
    data["models"]["primary"]["long_input_usd_per_mtok"] = "4.00"
    data["models"]["primary"]["long_output_usd_per_mtok"] = "20.00"

    with pytest.raises(ValidationError, match="long"):
        GatewayConfig.model_validate(data)


def test_gw13_the_default_output_limit_cannot_be_above_the_ceiling() -> None:
    data = config_data()
    data["limits"]["default_max_output_tokens"] = 8192

    with pytest.raises(ValidationError, match="max_output_tokens"):
        GatewayConfig.model_validate(data)


@pytest.mark.parametrize(
    ("field", "value"), [("max_retries", -1), ("max_retries", 6), ("timeout_seconds", 0)]
)
def test_gw13_retries_and_time_limits_have_to_be_sensible(field: str, value: int) -> None:
    data = config_data()
    data["models"]["primary"][field] = value

    with pytest.raises(ValidationError, match=field):
        GatewayConfig.model_validate(data)


@pytest.mark.parametrize("alias", ["cheap", "local"])
def test_gw13_a_fallback_has_to_be_a_free_model(alias: str) -> None:
    # The quota check prices the requested model only: a paid fallback would run unchecked.
    data = config_data()
    data["models"][alias]["fallback"] = "primary"

    with pytest.raises(ValidationError, match="free"):
        GatewayConfig.model_validate(data)


@pytest.mark.parametrize("part", ["input", "output"])
def test_gw13_a_request_estimate_cannot_be_zero(part: str) -> None:
    # An estimate of nothing is always admitted: the quota would be switched off.
    data = config_data()
    data["quota"]["request_estimate_tokens"]["assistant"][part] = 0

    with pytest.raises(ValidationError, match="request_estimate_tokens"):
        GatewayConfig.model_validate(data)


def test_gw13_a_negative_token_count_is_refused() -> None:
    with pytest.raises(ValueError, match="negative"):
        cost_micro_usd(model("primary"), input_tokens=100, output_tokens=-1)


def test_gw13_a_held_amount_has_to_last_some_time() -> None:
    data = config_data()
    data["quota"]["reservation_ttl_seconds"] = 0

    with pytest.raises(ValidationError, match="reservation_ttl_seconds"):
        GatewayConfig.model_validate(data)
