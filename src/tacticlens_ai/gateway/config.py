"""Gateway configuration: models, prices, time limits, retries and quotas.

The values live in ``config/models.toml``. Model names and prices are never
written in code. A configuration that would let a paid model run without a price
is refused when it is loaded, not when the first invoice arrives.
"""

import tomllib
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Any, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from tacticlens_ai.usage.base import PURPOSES, Purpose

MICRO_USD_PER_USD = 1_000_000


def _decimal_from_string(value: Any) -> Decimal:
    # A TOML float such as 0.1 is a binary fraction; money has to be exact.
    if not isinstance(value, str):
        raise ValueError('an amount of money has to be written as a string, for example "2.00"')
    try:
        return Decimal(value)  # pydantic refuses NaN and infinity for a Decimal field
    except InvalidOperation:
        raise ValueError(f"{value!r} is not a decimal number") from None


Money = Annotated[Decimal, BeforeValidator(_decimal_from_string), Field(ge=0)]


def _micro_usd(amount: Decimal, name: str) -> int:
    micro = amount * MICRO_USD_PER_USD
    if micro != micro.to_integral_value():
        raise ValueError(f"{name} has more than six decimal places")
    return int(micro)


class _Section(BaseModel):
    # A misspelled key is an error: a silently ignored "max_retrys" would leave the default.
    model_config = ConfigDict(extra="forbid", frozen=True)


class ModelConfig(_Section):
    litellm_model: str = Field(min_length=1)  # "<provider>/<model id>", as LiteLLM names it
    api_base: str = Field(min_length=1)
    free: bool = False
    # US dollars per million tokens, which is the same number as micro-USD per token.
    input_usd_per_mtok: Money
    output_usd_per_mtok: Money
    # Some models charge more for the whole request when the prompt is longer than this.
    long_prompt_threshold_tokens: int | None = Field(default=None, gt=0)
    long_input_usd_per_mtok: Money | None = None
    long_output_usd_per_mtok: Money | None = None
    timeout_seconds: float = Field(gt=0)
    max_retries: int = Field(ge=0, le=5)
    fallback: str | None = None  # alias of the model that answers when this one cannot

    @model_validator(mode="after")
    def _prices_are_deliberate(self) -> Self:
        long_prices = (self.long_input_usd_per_mtok, self.long_output_usd_per_mtok)
        if (self.long_prompt_threshold_tokens is None) != all(p is None for p in long_prices) or (
            self.long_prompt_threshold_tokens is not None and None in long_prices
        ):
            raise ValueError(
                "long_prompt_threshold_tokens, long_input_usd_per_mtok and "
                "long_output_usd_per_mtok have to be set together"
            )
        prices = [self.input_usd_per_mtok, self.output_usd_per_mtok]
        prices += [p for p in long_prices if p is not None]
        if self.free and any(prices):
            raise ValueError("a model declared free cannot carry a price")
        if not self.free and not all(prices):
            raise ValueError(
                "a price of zero has to be declared on purpose with free = true; "
                "otherwise a missing price would let a paid model run uncounted"
            )
        return self


class Limits(_Section):
    max_input_chars: int = Field(gt=0)
    default_max_output_tokens: int = Field(gt=0)
    max_output_tokens: int = Field(gt=0)

    @model_validator(mode="after")
    def _default_within_ceiling(self) -> Self:
        if self.default_max_output_tokens > self.max_output_tokens:
            raise ValueError("default_max_output_tokens is larger than max_output_tokens")
        return self


class Retry(_Section):
    # Seconds to wait before the first retry, the second retry, and so on.
    backoff_seconds: tuple[Annotated[float, Field(ge=0)], ...]


class TokenEstimate(_Section):
    # Not zero: an estimate that costs nothing is always admitted, whatever the quota says.
    input: int = Field(gt=0)
    output: int = Field(gt=0)


class Quota(_Section):
    default_team_monthly_usd: Money
    system_monthly_usd: Money
    # What one request of each purpose is expected to use; priced with the requested model,
    # it is the amount a request must find in the quota to be admitted.
    request_estimate_tokens: dict[Purpose, TokenEstimate]
    reservation_ttl_seconds: int = Field(gt=0)

    @model_validator(mode="after")
    def _complete(self) -> Self:
        missing = [p for p in PURPOSES if p not in self.request_estimate_tokens]
        if missing:
            raise ValueError(f"request_estimate_tokens has no entry for: {', '.join(missing)}")
        _micro_usd(self.default_team_monthly_usd, "default_team_monthly_usd")
        _micro_usd(self.system_monthly_usd, "system_monthly_usd")
        return self

    @property
    def default_team_monthly_micro_usd(self) -> int:
        return _micro_usd(self.default_team_monthly_usd, "default_team_monthly_usd")

    @property
    def system_monthly_micro_usd(self) -> int:
        return _micro_usd(self.system_monthly_usd, "system_monthly_usd")


class Fallback(_Section):
    # An evaluation measures the model it names. The rule holds without this table too.
    disabled_for_purposes: tuple[Purpose, ...] = ("evaluation",)


class GatewayConfig(_Section):
    models: dict[str, ModelConfig] = Field(min_length=1)
    limits: Limits
    retry: Retry
    quota: Quota
    fallback: Fallback = Fallback()

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        for alias, model in self.models.items():
            if model.fallback is None:
                continue
            if model.fallback == alias:
                raise ValueError(f"model {alias!r} names itself as its fallback")
            if model.fallback not in self.models:
                raise ValueError(
                    f"model {alias!r} falls back to {model.fallback!r}, which is not configured"
                )
            if not self.models[model.fallback].free:
                # The quota check prices the requested model only.
                raise ValueError(
                    f"model {alias!r} falls back to {model.fallback!r}, which is not free: "
                    "a paid fallback would be called without a quota check"
                )
        most_retries = max(model.max_retries for model in self.models.values())
        if len(self.retry.backoff_seconds) < most_retries:
            raise ValueError(
                f"retry.backoff_seconds has {len(self.retry.backoff_seconds)} waits, "
                f"but a model is retried up to {most_retries} times"
            )
        return self


def with_ollama_at(config: GatewayConfig, url: str) -> GatewayConfig:
    """The same configuration with another address for the models that run in Ollama."""
    models = {
        alias: model.model_copy(update={"api_base": url})
        if model.litellm_model.startswith("ollama_chat/")
        else model
        for alias, model in config.models.items()
    }
    return config.model_copy(update={"models": models})


def load_gateway_config(path: str | Path) -> GatewayConfig:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"gateway configuration file not found: {path}")
    with path.open("rb") as file:
        return GatewayConfig.model_validate(tomllib.load(file))
