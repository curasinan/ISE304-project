"""What the service tells its monitoring: one small object for each thing that happened.

The gateway, the assistant and the HTTP layer report through ``Observers``. They know
neither Prometheus nor Langfuse, and no monitor can change what they do: an error in a
monitor is logged and dropped.

Some events carry texts (the messages of a call, a question, an answer). A monitor that
hands them on has to be able to leave them out; see ``tracing.py``.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from tacticlens_ai.usage.base import Purpose, QuotaScope, UsageRecord

logger = logging.getLogger("tacticlens_ai.observability")


@dataclass(frozen=True)
class PromptRef:
    """Which system prompt a call was made with. The version is computed from its text."""

    name: str
    version: str


@dataclass(frozen=True)
class CallStarted:
    """One attempt to call a model begins."""

    attempt_id: str
    request_id: str
    attempt_no: int
    purpose: Purpose
    model: str  # its provider name, e.g. "anthropic/claude-sonnet-5-6"
    max_tokens: int
    messages: list[dict[str, Any]]
    prompt: PromptRef | None


@dataclass(frozen=True)
class CallFinished:
    """The attempt is over, with or without an answer. Every ``CallStarted`` gets one."""

    record: UsageRecord
    output: dict[str, Any] | None  # the message of the model; None when there is none


@dataclass(frozen=True)
class QuotaRefused:
    purpose: Purpose
    scope: QuotaScope


@dataclass(frozen=True)
class UsageNotStored:
    """A model was called and its usage record could not be written."""

    model: str


@dataclass(frozen=True)
class QuestionStarted:
    """A question was admitted; model calls with the same request ID belong to it."""

    request_id: str
    purpose: Purpose
    question: str
    prompt: PromptRef


@dataclass(frozen=True)
class QuestionFinished:
    """The outcome of a question, also of one that was refused before any model call."""

    request_id: str | None  # None when the question was refused before it was admitted
    purpose: Purpose
    status: str  # the status of the answer, or the code of the error
    seconds: float
    model: str | None
    model_calls: int
    fallback_used: bool
    tools: tuple[str, ...]
    ungrounded_numbers: int
    answer: str | None


@dataclass(frozen=True)
class RequestFinished:
    """One HTTP request was answered."""

    route: str  # the path of the route, never the path that was asked for
    method: str
    status: int
    seconds: float


class Observer:
    """A monitor. It overrides the events it needs; the others do nothing.

    The methods are called on the event loop, in the middle of a request: they have to
    be quick and must not wait for a network.
    """

    def call_started(self, event: CallStarted) -> None: ...

    def call_finished(self, event: CallFinished) -> None: ...

    def quota_refused(self, event: QuotaRefused) -> None: ...

    def usage_not_stored(self, event: UsageNotStored) -> None: ...

    def question_started(self, event: QuestionStarted) -> None: ...

    def question_finished(self, event: QuestionFinished) -> None: ...

    def request_finished(self, event: RequestFinished) -> None: ...

    def close(self) -> None:
        """Send what is still waiting. Called once, when the service stops; it may block."""


class Observers(Observer):
    """Passes every event on to each monitor, whatever the others do."""

    def __init__(self, observers: Sequence[Observer] = ()) -> None:
        self._observers = tuple(observers)

    def _tell(self, name: str, *event: object) -> None:
        for observer in self._observers:
            try:
                getattr(observer, name)(*event)
            except Exception as error:
                # Only the kind of error: its text could quote a message.
                logger.warning(
                    "monitoring failed: %s in %s.%s",
                    type(error).__name__,
                    type(observer).__name__,
                    name,
                )

    def call_started(self, event: CallStarted) -> None:
        self._tell("call_started", event)

    def call_finished(self, event: CallFinished) -> None:
        self._tell("call_finished", event)

    def quota_refused(self, event: QuotaRefused) -> None:
        self._tell("quota_refused", event)

    def usage_not_stored(self, event: UsageNotStored) -> None:
        self._tell("usage_not_stored", event)

    def question_started(self, event: QuestionStarted) -> None:
        self._tell("question_started", event)

    def question_finished(self, event: QuestionFinished) -> None:
        self._tell("question_finished", event)

    def request_finished(self, event: RequestFinished) -> None:
        self._tell("request_finished", event)

    def close(self) -> None:
        self._tell("close")
