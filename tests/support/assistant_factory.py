"""Builds an assistant for unit tests: real service, real gateway, scripted model and provider.

The model is the scripted stand-in of the gateway tests: a test writes down what
the model does on each call (ask for tools, answer, fail). The metrics provider
is ``SpyProvider``. Nothing here talks to a network.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from support.fake_llm import PRIMARY, FakeLLMClient, Reply, Step
from support.gateway_factory import Harness, config_data, make_gateway
from support.metrics import COACH, MATCH, TEAM, SpyProvider
from tacticlens_ai.assistant import AssistantAnswer, AssistantConfig, AssistantService
from tacticlens_ai.gateway.llm import ModelCall, ToolCall
from tacticlens_ai.observability.events import Observer

SYSTEM_PROMPT = "You are the analyst assistant. Test prompt: answer from tool results only."
QUESTION = "How intensively did we press in this match?"


def assistant_config(**changes: Any) -> AssistantConfig:
    values: dict[str, Any] = {"system_prompt": SYSTEM_PROMPT}
    values.update(changes)
    return AssistantConfig(**values)


@dataclass
class Rig:
    service: AssistantService
    h: Harness
    provider: SpyProvider

    @property
    def client(self) -> FakeLLMClient:
        return self.h.client

    def calls(self, model: str = PRIMARY) -> list[ModelCall]:
        return self.h.client.calls_to(model)


def make_assistant(
    script: dict[str, Step | list[Step]] | None = None,
    *,
    provider: SpyProvider | None = None,
    config: AssistantConfig | None = None,
    gateway_config: dict[str, Any] | None = None,
    timeout_seconds: float | None = None,
    observers: Sequence[Observer] = (),
) -> Rig:
    gateway_config = gateway_config or config_data()
    # Room for the system prompt, the tool definitions and the tool results of a question.
    gateway_config["limits"]["max_input_chars"] = 60_000
    h = make_gateway(
        script, config=gateway_config, timeout_seconds=timeout_seconds, observers=observers
    )
    provider = provider or SpyProvider()
    service = AssistantService(
        gateway=h.gateway,
        provider=provider,
        config=config or assistant_config(),
        observers=observers,
    )
    return Rig(service=service, h=h, provider=provider)


def tool_call(name: str, arguments: str = "{}", call_id: str | None = None) -> ToolCall:
    return ToolCall(id=call_id or f"toolu_{name}", name=name, arguments=arguments)


OWN_METRICS = tool_call("team_metrics", '{"team": "own"}')
OWN_SHOTS = tool_call("shots", '{"team": "own"}')


def asks_for(*calls: ToolCall, **changes: Any) -> Reply:
    """The model asks for tools instead of answering."""
    values: dict[str, Any] = {"text": "", "tool_calls": calls, "finish_reason": "tool_calls"}
    values.update(changes)
    return Reply(**values)


def says(text: str, **changes: Any) -> Reply:
    """The model answers in text."""
    return Reply(text=text, **changes)


async def ask(rig: Rig, question: str = QUESTION, **changes: Any) -> AssistantAnswer:
    values: dict[str, Any] = {
        "question": question,
        "match_id": MATCH,
        "team_id": TEAM,
        "ctx": COACH,
    }
    values.update(changes)
    return await rig.service.ask(**values)


async def rows(rig: Rig) -> list[Any]:
    """Every usage row that was written, oldest first."""
    return await rig.h.store.list_records()
