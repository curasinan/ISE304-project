"""The LLM gateway: one entry point for every model call of the platform."""

from collections.abc import Sequence
from typing import TYPE_CHECKING

from tacticlens_ai.gateway.config import (
    GatewayConfig,
    ModelConfig,
    load_gateway_config,
    with_ollama_at,
)
from tacticlens_ai.gateway.errors import (
    AllModelsFailed,
    GatewayError,
    InputTooLarge,
    ProviderRejected,
    QuotaExceeded,
    UnknownModel,
)
from tacticlens_ai.gateway.gateway import Gateway
from tacticlens_ai.gateway.schemas import (
    Admission,
    LLMRequest,
    LLMResult,
    MonthBudget,
    StreamEvent,
)

if TYPE_CHECKING:
    from tacticlens_ai.observability.events import Observer
    from tacticlens_ai.settings import Settings

__all__ = [
    "Admission",
    "AllModelsFailed",
    "Gateway",
    "GatewayConfig",
    "GatewayError",
    "InputTooLarge",
    "LLMRequest",
    "LLMResult",
    "ModelConfig",
    "MonthBudget",
    "ProviderRejected",
    "QuotaExceeded",
    "StreamEvent",
    "UnknownModel",
    "build_gateway",
    "load_gateway_config",
    "with_ollama_at",
]


def build_gateway(settings: "Settings", *, observers: "Sequence[Observer]" = ()) -> Gateway:
    """A gateway on LiteLLM and one of the usage stores, as the settings describe it."""
    # Imported here: LiteLLM is slow to import, and only a running service needs it.
    from tacticlens_ai.gateway.client import LiteLLMClient
    from tacticlens_ai.usage import PostgresUsageStore, SqliteUsageStore

    config = load_gateway_config(settings.gateway_config)
    if settings.ollama_url is not None:
        config = with_ollama_at(config, settings.ollama_url)
    return Gateway(
        config=config,
        client=LiteLLMClient(config, anthropic_api_key=settings.anthropic_api_key),
        store=(
            SqliteUsageStore(settings.usage_db)
            if settings.database_url is None
            else PostgresUsageStore(settings.database_url.get_secret_value())
        ),
        observers=observers,
    )
