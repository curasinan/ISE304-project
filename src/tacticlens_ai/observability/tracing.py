"""Traces in Langfuse: every model call with its prompt version, input, output and time (FR-38).

One question is one trace. Its ID is computed from the request ID of the answer, so the
trace of an answer can be found without storing anything. A call outside of a question is
a trace of its own.

What leaves the service: the texts of a question (they can hold names of players), the
model, tokens, cost, times and the request ID. Never the user, the team or the match: who
asked is in the usage records, under the same request ID. ``TACTICLENS_TRACE_CONTENT=false``
keeps the texts here too.

The SDK sends in a background thread. A service that cannot be reached costs the traces
and nothing else.
"""

import hashlib
import logging
from typing import TYPE_CHECKING, Any

from tacticlens_ai.observability.events import (
    CallFinished,
    CallStarted,
    Observer,
    PromptRef,
    QuestionFinished,
    QuestionStarted,
)
from tacticlens_ai.observability.prompts import find_prompt
from tacticlens_ai.usage.base import Purpose

if TYPE_CHECKING:
    from langfuse import Langfuse, LangfuseGeneration, LangfuseSpan
    from langfuse.model import TextPromptClient

    from tacticlens_ai.settings import Settings

logger = logging.getLogger("tacticlens_ai.observability")

_ANSWERS = frozenset({"answered", "no_data", "refused"})
# The fields of a message that a reader of a trace needs. The others (thinking blocks with
# their signatures) are for the provider only.
_MESSAGE_FIELDS = ("role", "content", "tool_calls", "tool_call_id")


def trace_id(request_id: str) -> str:
    """The ID of the trace in Langfuse for a request ID (as ``Langfuse.create_trace_id``)."""
    return hashlib.sha256(request_id.encode("utf-8")).digest()[:16].hex()


def _readable(message: dict[str, Any]) -> dict[str, Any]:
    return {name: message[name] for name in _MESSAGE_FIELDS if message.get(name) is not None}


class LangfuseTracing(Observer):
    def __init__(self, client: "Langfuse", *, content: bool = True) -> None:
        self.client = client
        self._content = content
        self._questions: dict[str, LangfuseSpan] = {}  # by request ID, while they are open
        self._calls: dict[str, LangfuseGeneration] = {}  # by attempt ID, while they are open
        self._linked: dict[PromptRef, TextPromptClient] = {}
        self._not_linked_because = ""

    def link_prompt(self, prompt: PromptRef, text: str) -> bool:
        """Look up the copy of a prompt in Langfuse, to link its calls to it. It may block.

        Returns whether it is linked now. Without a copy the traces still name the version
        that is computed from the text.
        """
        try:
            found = find_prompt(self.client, prompt, text)
        except Exception as error:
            reason = f"the prompts in Langfuse cannot be read ({type(error).__name__})"
        else:
            if found is not None:
                self._linked[prompt] = found
                logger.info("traces are linked to %s version %d", prompt.name, found.version)
                return True
            reason = (
                f"prompt {prompt.name} (text version {prompt.version}) is not in Langfuse: "
                "traces are not linked to it. scripts/push_prompt.py copies it there."
            )
        if reason != self._not_linked_because:  # the service asks again and again
            self._not_linked_because = reason
            logger.warning("%s", reason)
        return False

    def flush(self) -> None:
        self.client.flush()

    def close(self) -> None:
        """Send what is waiting. It may block for some seconds.

        A web server that stops cancels the requests it has waited for long enough, and does
        not wait until they have reported their end. They are ended here, or their traces
        would be lost with everything that explains them.
        """
        for spans in (self._calls, self._questions):
            for key in list(spans):
                span = spans.pop(key, None)
                if span is not None:
                    span.update(level="ERROR", status_message="cancelled")
                    span.end()
        self.client.shutdown()

    # --- events -------------------------------------------------------------------

    def question_started(self, event: QuestionStarted) -> None:
        with self._labels("assistant-question", event.purpose, event.prompt):
            self._questions[event.request_id] = self.client.start_observation(
                trace_context={"trace_id": trace_id(event.request_id)},
                name="assistant-question",
                as_type="span",
                input=event.question if self._content else None,
                metadata={"request_id": event.request_id},
            )

    def question_finished(self, event: QuestionFinished) -> None:
        if event.request_id is None:
            return  # refused before any model call
        span = self._questions.pop(event.request_id, None)
        if span is None:
            return
        failed = event.status not in _ANSWERS
        span.update(
            output=event.answer if self._content else None,
            level="ERROR" if failed else "DEFAULT",
            status_message=event.status if failed else None,
            metadata={
                "status": event.status,
                "model": event.model,
                "model_calls": event.model_calls,
                "fallback_used": event.fallback_used,
                "tools": list(event.tools),
                "ungrounded_numbers": event.ungrounded_numbers,
            },
        )
        span.end()

    def call_started(self, event: CallStarted) -> None:
        question = self._questions.get(event.request_id)
        name = f"{event.purpose}-call" if question is None else "assistant-question"
        with self._labels(name, event.purpose, event.prompt):
            details: dict[str, Any] = {
                "name": "model-call",
                "as_type": "generation",
                "input": [_readable(m) for m in event.messages] if self._content else None,
                "model": event.model,
                "model_parameters": {"max_tokens": event.max_tokens},
                "metadata": {"request_id": event.request_id, "attempt": event.attempt_no},
                "prompt": self._linked.get(event.prompt) if event.prompt else None,
            }
            if question is None:
                context = {"trace_id": trace_id(event.request_id)}
                call = self.client.start_observation(trace_context=context, **details)
            else:
                call = question.start_observation(**details)
        self._calls[event.attempt_id] = call

    def call_finished(self, event: CallFinished) -> None:
        record = event.record
        call = self._calls.pop(record.attempt_id, None)
        if call is None:
            return
        tokens = {"input": record.input_tokens, "output": record.output_tokens}
        failed = record.status != "ok"
        call.update(
            output=_readable(event.output) if event.output and self._content else None,
            usage_details={name: count for name, count in tokens.items() if count is not None},
            # Always given, a zero too: Langfuse would work out a price of its own.
            cost_details={"total": record.cost_micro_usd / 1_000_000},
            level="ERROR" if failed else "DEFAULT",
            status_message=record.error_kind if failed else None,
            metadata={"status": record.status, "cost_estimated": record.cost_estimated},
        )
        call.end()

    @staticmethod
    def _labels(trace_name: str, purpose: Purpose, prompt: PromptRef | None) -> Any:
        from langfuse import propagate_attributes

        return propagate_attributes(
            trace_name=trace_name,
            tags=[purpose],
            version=prompt.version if prompt is not None else None,
        )


def build_tracing(settings: "Settings") -> LangfuseTracing | None:
    """Tracing as the settings describe it, or None when the keys are not set."""
    keys = {
        "LANGFUSE_PUBLIC_KEY": settings.langfuse_public_key,
        "LANGFUSE_SECRET_KEY": settings.langfuse_secret_key,
    }
    missing = [name for name, key in keys.items() if key is None]
    if missing:
        if len(missing) < len(keys):
            logger.warning("tracing is off: %s is not set", missing[0])
        return None

    # Imported here: a service without keys does not need the SDK.
    from langfuse import Langfuse
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider

    public_key, secret_key = (key.get_secret_value() for key in keys.values() if key is not None)
    client = Langfuse(
        public_key=public_key,
        secret_key=secret_key,
        base_url=settings.langfuse_base_url,
        environment=settings.langfuse_environment,
        # A provider of its own. The SDK would register one for the whole process, and
        # the traces of any other library in it could then end up in Langfuse.
        tracer_provider=TracerProvider(resource=Resource({"service.name": "tacticlens-ai"})),
    )
    return LangfuseTracing(client, content=settings.trace_content)
