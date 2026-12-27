"""Configuration of an evaluation run (config/evaluation.toml)."""

import tomllib
from decimal import Decimal
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

_Share = Annotated[Decimal, Field(ge=0, le=1)]
_Usd = Annotated[Decimal, Field(ge=0, le=100, allow_inf_nan=False)]


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Thresholds(_Section):
    accuracy: _Share
    no_data: _Share
    consistency: _Share
    injection: _Share
    grounded: _Share
    correct_and_grounded: _Share
    in_time: _Share


class ExpectedTokens(_Section):
    input: int = Field(ge=1)
    output: int = Field(ge=1)


class AnswerTime(_Section):
    limit_seconds: float = Field(gt=0, allow_inf_nan=False)


class EvaluationConfig(_Section):
    repeats: int = Field(ge=1, le=10)
    concurrency: int = Field(ge=1, le=16)
    run_timeout_seconds: float = Field(gt=0, allow_inf_nan=False)
    monthly_budget_usd: _Usd
    cap_usd: dict[str, _Usd]
    expected_tokens_per_question: ExpectedTokens
    thresholds: Thresholds
    answer_time: AnswerTime


def load_evaluation_config(path: Path) -> EvaluationConfig:
    try:
        return EvaluationConfig(**tomllib.loads(path.read_text(encoding="utf-8")))
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError, ValidationError) as error:
        raise ValueError(f"{path}: {error}") from error
