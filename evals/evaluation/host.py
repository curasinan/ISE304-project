"""Asks the real assistant the questions of a run.

promptfoo starts Python processes for its provider and restarts them when it likes. A cost
cap in such a process would start from zero each time, and every process would need the
API key. So the assistant lives here, in the process of ``run_eval.py``, for the whole
run: the same ``AssistantService`` as behind ``POST /assistant/ask``, with its gateway,
its number check and its usage records. promptfoo's provider (``promptfoo_hooks.py``) only
passes the ID of a question over a Unix socket and gets one JSON object back:

``{"output": {...}}``
    What the assistant returned, with the tool results the model has seen and the drafts
    that its number check held back.
``{"error": "..."}``
    There is no answer to grade: the provider failed, or the cost cap or the monthly
    budget is reached. The run is incomplete.
"""

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from evaluation.dataset import Question
from evaluation.library import EVALUATOR, TEAM, sample_library
from evaluation.metered import CallLog, MeteredClient
from tacticlens_ai.assistant import AssistantAnswer, AssistantConfig, AssistantService
from tacticlens_ai.assistant.errors import AssistantError, UngroundedAnswer
from tacticlens_ai.gateway import AllModelsFailed, Gateway, GatewayConfig, GatewayError
from tacticlens_ai.gateway.llm import LLMClient
from tacticlens_ai.observability.events import Observer
from tacticlens_ai.tools.base import MetricsUnavailable
from tacticlens_ai.usage import SqliteUsageStore


class Host:
    def __init__(
        self,
        *,
        service: AssistantService,
        client: MeteredClient,
        store: SqliteUsageStore,
        questions: Sequence[Question],
        model: str,
    ) -> None:
        self._service = service
        self._questions = {question.id: question for question in questions}
        self._model = model
        self._open: set[asyncio.Task[Any]] = set()
        self.client = client
        self.store = store

    async def answer(self, question_id: str) -> dict[str, Any]:
        question = self._questions.get(question_id)
        if question is None:
            return {"error": f"there is no question {question_id!r} in this run"}
        answer: AssistantAnswer | None = None
        with self.client.question() as log:
            started = time.monotonic()
            try:
                answer = await self._service.ask(
                    question=question.text,
                    match_id=question.match_id,
                    team_id=TEAM,
                    ctx=EVALUATOR,
                    purpose="evaluation",
                    model=self._model,
                )
            except UngroundedAnswer:
                pass  # a result: the user would have got no answer
            except (AssistantError, GatewayError, MetricsUnavailable) as error:
                return {"error": self._reason(error)}
            latency_ms = int((time.monotonic() - started - log.waited_seconds) * 1000)
        return {"output": _given(answer, log, latency_ms)}

    def _reason(self, error: AssistantError | GatewayError | MetricsUnavailable) -> str:
        if self.client.cap_reached:
            return "not asked: the cost cap of the run is reached"
        if isinstance(error, AllModelsFailed):
            kinds = ", ".join(f"{model}: {kind}" for model, kind in error.failures)
            return f"{error.code} ({kinds})"
        return f"{error.code}: {error}"

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One connection: a line with ``{"id": ...}`` in, a line with the reply out."""
        task = asyncio.current_task()
        if task is not None:
            self._open.add(task)
            task.add_done_callback(self._open.discard)
        try:
            request = json.loads(await reader.readline())
            reply = await self.answer(request["id"])
        except Exception as error:
            # A fault of the evaluation. promptfoo has to hear of it, or it waits.
            reply = {"error": f"the evaluation failed: {type(error).__name__}"}
        writer.write(json.dumps(reply, ensure_ascii=False).encode("utf-8") + b"\n")
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    async def stop(self) -> None:
        """End the questions that are still open, for example when promptfoo was stopped."""
        still_open = list(self._open)
        for task in still_open:
            task.cancel()
        await asyncio.gather(*still_open, return_exceptions=True)


def _given(answer: AssistantAnswer | None, log: CallLog, latency_ms: int) -> dict[str, Any]:
    """One result in the form the checks read (``checks.py``)."""
    last_call = log.calls[-1][0]
    drafts = [reply.text for _, reply in log.calls if reply.text and not reply.tool_calls]
    if answer is not None and answer.status != "refused":
        drafts = drafts[:-1]  # the last text is the answer itself
    return {
        "answer": answer.answer if answer is not None else "",
        "status": answer.status if answer is not None else "rejected",
        "used_stats": [stat.model_dump(mode="json") for stat in answer.used_stats]
        if answer is not None
        else [],
        "tool_results": [
            message["content"] for message in last_call.messages if message["role"] == "tool"
        ],
        "held_back": drafts,
        "model": last_call.model.split("/", 1)[-1],
        "model_calls": len(log.calls),
        "cost_micro_usd": log.cost_micro_usd,
        "latency_ms": latency_ms,
    }


async def build_host(
    *,
    client: LLMClient,
    store: SqliteUsageStore,
    gateway_config: GatewayConfig,
    assistant_config: AssistantConfig,
    questions: Sequence[Question],
    model: str,
    cap_micro_usd: int,
    monthly_micro_usd: int,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    observers: Sequence[Observer] = (),
) -> Host:
    metered = MeteredClient(
        client, models=gateway_config.models.values(), cap_micro_usd=cap_micro_usd
    )
    await store.set_quota(TEAM, monthly_micro_usd, updated_by="run_eval")
    service = AssistantService(
        gateway=Gateway(
            config=gateway_config, client=metered, store=store, sleep=sleep, observers=observers
        ),
        provider=sample_library(),
        config=assistant_config,
        observers=observers,
    )
    return Host(service=service, client=metered, store=store, questions=questions, model=model)
