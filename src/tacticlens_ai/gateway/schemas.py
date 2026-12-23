"""What callers send to the gateway and what they get back."""

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from tacticlens_ai.gateway.llm import ToolCall
from tacticlens_ai.observability.events import PromptRef
from tacticlens_ai.usage.base import Purpose


class LLMRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    team_id: str = Field(min_length=1)  # who is charged
    user_id: str = Field(min_length=1)
    purpose: Purpose  # why the model is called
    model: str = "primary"  # alias from the configuration, never a provider model name
    messages: list[dict[str, Any]] = Field(min_length=1)  # OpenAI chat format
    tools: list[dict[str, Any]] | None = None
    max_tokens: int | None = Field(default=None, gt=0)
    # False: fail when the requested model fails. The assistant uses it to restart a
    # question on the local model itself instead of switching models in mid-conversation.
    allow_fallback: bool = True
    # The system prompt among the messages, for the trace of the call (FR-38).
    prompt: PromptRef | None = None


@dataclass
class Admission:
    """One admitted request: its share of the quota is held until it is released.

    All model calls made under one admission belong to one request: they share its
    ``request_id`` and their attempts are numbered through.
    """

    team_id: str
    purpose: Purpose
    request_id: str
    reservation_id: str | None  # None when nothing had to be held (a free model)
    attempts: int = 0
    # The estimate that was checked against the quota. A request on a dearer model needs
    # an admission of its own.
    held_micro_usd: int = 0
    # A usage row of this request could not be written: the held amount is then not given
    # back, so that the spend keeps counting until the hold runs out by itself.
    unrecorded: bool = False


@dataclass(frozen=True)
class LLMResult:
    request_id: str
    text: str
    message: dict[str, Any]  # the assistant message, to be appended unchanged
    tool_calls: tuple[ToolCall, ...]
    finish_reason: str
    model: str  # alias of the model that answered
    provider_model: str  # its provider name, e.g. "anthropic/claude-sonnet-5-6"
    fallback_used: bool
    input_tokens: int | None
    output_tokens: int | None
    cost_micro_usd: int  # all attempts of this call, failed ones included
    cost_estimated: bool
    latency_ms: int  # the whole call, waits between retries included


@dataclass(frozen=True)
class MonthBudget:
    """What all teams together have spent in a calendar month (UTC), and their limit."""

    month: str
    spent_micro_usd: int
    limit_micro_usd: int


@dataclass(frozen=True)
class StreamEvent:
    type: Literal["delta", "done", "error"]
    text: str = ""  # delta
    result: LLMResult | None = None  # done
    code: str | None = None  # error
    message: str | None = None  # error
