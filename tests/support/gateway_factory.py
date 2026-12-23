"""Builds a gateway for unit tests: real gateway, real SQLite store (in memory), scripted provider.

The numbers are chosen so that they are easy to check by hand. The scripted
provider answers with 100 input and 50 output tokens unless a test says
otherwise; on the primary model (2 and 10 US dollars per million tokens) that is
100 x 2 + 50 x 10 = 700 millionths of a dollar. The estimate of one request in
this configuration is the same amount, because the configured estimate is also
100 input and 50 output tokens.

The time limit of a model call is long by default, so that a slow test machine
cannot turn an answer into a timeout. Tests about a provider that never answers
pass ``timeout_seconds=FAST_TIMEOUT``.
"""

import copy
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from support.fake_llm import FakeLLMClient, Step
from tacticlens_ai.gateway import Gateway, GatewayConfig, LLMRequest
from tacticlens_ai.observability.events import Observer
from tacticlens_ai.usage import SqliteUsageStore

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
ONE_REQUEST = 700  # micro-USD, see the module docstring
DEFAULT_TIMEOUT = 5.0
FAST_TIMEOUT = 0.05

_BASE_CONFIG: dict[str, Any] = {
    "models": {
        "primary": {
            "litellm_model": "anthropic/claude-sonnet-5-6",
            "api_base": "https://api.anthropic.com",
            "input_usd_per_mtok": "2.00",
            "output_usd_per_mtok": "10.00",
            "timeout_seconds": DEFAULT_TIMEOUT,
            "max_retries": 2,
            "fallback": "local",
        },
        "cheap": {
            "litellm_model": "anthropic/claude-haiku-5-5",
            "api_base": "https://api.anthropic.com",
            "input_usd_per_mtok": "0.10",
            "output_usd_per_mtok": "0.50",
            "long_prompt_threshold_tokens": 100_000,
            "long_input_usd_per_mtok": "0.50",
            "long_output_usd_per_mtok": "2.50",
            "timeout_seconds": DEFAULT_TIMEOUT,
            "max_retries": 2,
            "fallback": "local",
        },
        "local": {
            "litellm_model": "ollama_chat/llama3.1:8b",
            "api_base": "http://localhost:11434",
            "free": True,
            "input_usd_per_mtok": "0",
            "output_usd_per_mtok": "0",
            "timeout_seconds": DEFAULT_TIMEOUT,
            "max_retries": 0,
        },
    },
    "limits": {
        "max_input_chars": 2000,
        "default_max_output_tokens": 1024,
        "max_output_tokens": 4096,
    },
    "retry": {"backoff_seconds": [0.5, 2.0]},
    "quota": {
        "default_team_monthly_usd": "5.00",
        "system_monthly_usd": "100.00",
        "request_estimate_tokens": {
            "assistant": {"input": 100, "output": 50},
            "report": {"input": 100, "output": 50},
            "evaluation": {"input": 100, "output": 50},
        },
        "reservation_ttl_seconds": 600,
    },
    "fallback": {"disabled_for_purposes": ["evaluation"]},
}


def config_data() -> dict[str, Any]:
    """A fresh copy of the test configuration, in the shape of the TOML file."""
    return copy.deepcopy(_BASE_CONFIG)


class Clock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@dataclass
class Harness:
    gateway: Gateway
    client: FakeLLMClient
    store: SqliteUsageStore
    clock: Clock
    sleeps: list[float] = field(default_factory=list)


def make_gateway(
    script: dict[str, Step | list[Step]] | None = None,
    *,
    config: dict[str, Any] | None = None,
    store: SqliteUsageStore | None = None,
    timeout_seconds: float | None = None,
    observers: Sequence[Observer] = (),
) -> Harness:
    config = config or config_data()
    if timeout_seconds is not None:
        for model in config["models"].values():
            model["timeout_seconds"] = timeout_seconds
    client = FakeLLMClient(script)
    store = store or SqliteUsageStore(":memory:")
    clock = Clock()
    sleeps: list[float] = []

    async def record_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    gateway = Gateway(
        config=GatewayConfig.model_validate(config),
        client=client,
        store=store,
        clock=clock,
        sleep=record_sleep,
        observers=observers,
    )
    return Harness(gateway=gateway, client=client, store=store, clock=clock, sleeps=sleeps)


def ask(**changes: Any) -> LLMRequest:
    values: dict[str, Any] = {
        "team_id": "t-01",
        "user_id": "u-01",
        "purpose": "assistant",
        "model": "primary",
        "messages": [{"role": "user", "content": "What was our PPDA in this match?"}],
    }
    values.update(changes)
    return LLMRequest(**values)


async def in_flight(h: Harness, team_id: str = "t-01") -> int:
    """Micro-USD that requests of this team hold in reserve right now."""
    return await h.store.reserved(team_id, h.clock().strftime("%Y-%m"), now=h.clock())
