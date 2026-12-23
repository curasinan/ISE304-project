"""The numbers of the service for Prometheus (``GET /metrics``).

No label names a team, a user or a match: such a label would put personal data into the
monitoring and make a new series for each of them. The cost per team is in the usage
records. The counters start at zero when the service starts; Prometheus expects that.
What has to survive a restart, the spend of the month, is read from the usage records.
"""

from collections.abc import Iterable
from typing import TYPE_CHECKING, get_args

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    PlatformCollector,
    ProcessCollector,
    disable_created_metrics,
)
from prometheus_client.exposition import choose_encoder

from tacticlens_ai.observability.events import (
    CallFinished,
    Observer,
    QuestionFinished,
    QuotaRefused,
    RequestFinished,
    UsageNotStored,
)
from tacticlens_ai.usage.base import PURPOSES, AttemptStatus, QuotaScope

if TYPE_CHECKING:
    from tacticlens_ai.gateway.schemas import MonthBudget

# A second series with the start time of every counter; nothing here reads it.
disable_created_metrics()

# Why an attempt failed: the kinds of ``ProviderError``, and "abandoned" (nobody waited
# for the answer any more).
ERROR_KINDS = (
    "timeout",
    "rate_limited",
    "server_error",
    "connection",
    "auth",
    "not_found",
    "bad_request",
    "incomplete",
    "abandoned",
)
# How a question can end: the status of an answer, or the code of an error.
OUTCOMES = (
    "answered",
    "no_data",
    "refused",
    "forbidden",
    "input_too_large",
    "quota_exceeded",
    "ungrounded_answer",
    "provider_rejected",
    "all_models_failed",
    "metrics_unavailable",
    "cancelled",
    "internal_error",
)
# The one path that users ask, and every status that it documents.
_ASK = ("/assistant/ask", "POST")
_ASK_STATUSES = (200, 400, 401, 402, 403, 413, 415, 422, 500, 502, 503)

# NFR-05 is about 10 seconds: both histograms of answers have a boundary there.
_REQUEST_SECONDS = (0.01, 0.05, 0.1, 0.5, 1, 2, 3, 4, 5, 7.5, 10, 15, 30, 60, 120, 300)
_QUESTION_SECONDS = (0.5, 1, 2, 3, 4, 5, 7.5, 10, 15, 30, 60, 120, 300)
_CALL_SECONDS = (0.25, 0.5, 1, 2, 3, 5, 7.5, 10, 20, 30, 45, 60, 120)


class ServiceMetrics(Observer):
    def __init__(self, models: Iterable[str]) -> None:
        self.registry = registry = CollectorRegistry()
        ProcessCollector(registry=registry)
        PlatformCollector(registry=registry)

        self._requests = Counter(
            "tacticlens_http_requests",
            "HTTP requests that were answered",
            ("route", "method", "status"),
            registry=registry,
        )
        self._request_seconds = Histogram(
            "tacticlens_http_request_duration_seconds",
            "Time to answer an HTTP request",
            ("route", "method"),
            buckets=_REQUEST_SECONDS,
            registry=registry,
        )
        self._questions = Counter(
            "tacticlens_assistant_questions",
            "Questions to the assistant by their outcome",
            ("purpose", "status"),
            registry=registry,
        )
        self._question_seconds = Histogram(
            "tacticlens_assistant_question_duration_seconds",
            "Time to answer a question, without questions refused before any model call",
            ("purpose",),
            buckets=_QUESTION_SECONDS,
            registry=registry,
        )
        self._fallbacks = Counter(
            "tacticlens_assistant_fallbacks",
            "Questions that started again on the local model",
            ("purpose",),
            registry=registry,
        )
        self._calls = Counter(
            "tacticlens_llm_calls",
            "Calls to a model, every attempt counted",
            ("model", "purpose", "status"),
            registry=registry,
        )
        self._errors = Counter(
            "tacticlens_llm_errors",
            "Calls to a model that failed, by the kind of failure",
            ("model", "kind"),
            registry=registry,
        )
        self._tokens = Counter(
            "tacticlens_llm_tokens",
            "Tokens that the providers reported",
            ("model", "purpose", "direction"),
            registry=registry,
        )
        self._cost = Counter(
            "tacticlens_llm_cost_usd",
            "Cost of the calls in US dollars, estimated where the provider reported no tokens",
            ("model", "purpose"),
            registry=registry,
        )
        self._call_seconds = Histogram(
            "tacticlens_llm_call_duration_seconds",
            "Time of one call to a model",
            ("model",),
            buckets=_CALL_SECONDS,
            registry=registry,
        )
        self._refusals = Counter(
            "tacticlens_llm_quota_refusals",
            "Requests refused because the monthly quota is used up",
            ("purpose", "scope"),
            registry=registry,
        )
        self._lost = Counter(
            "tacticlens_usage_records_lost",
            "Usage records that could not be written; their cost is missing in the quota",
            registry=registry,
        )
        self._month_cost = Gauge(
            "tacticlens_llm_month_cost_usd",
            "Recorded cost of all teams in this calendar month (UTC), in US dollars",
            registry=registry,
        )
        self._month_limit = Gauge(
            "tacticlens_llm_month_limit_usd",
            "Limit of all teams together for a calendar month, in US dollars",
            registry=registry,
        )
        self._store_up = Gauge(
            "tacticlens_usage_store_up",
            "1 when the usage records could be read and written for this page, else 0",
            registry=registry,
        )
        self._start_at_zero(tuple(models))

    def _start_at_zero(self, models: tuple[str, ...]) -> None:
        """Create the series that can appear, so that their first event is an increase."""
        self._request_seconds.labels(*_ASK)
        for http_status in _ASK_STATUSES:
            self._requests.labels(*_ASK, str(http_status))
        for purpose in PURPOSES:
            self._fallbacks.labels(purpose)
            self._question_seconds.labels(purpose)
            for outcome in OUTCOMES:
                self._questions.labels(purpose, outcome)
            for scope in get_args(QuotaScope):
                self._refusals.labels(purpose, scope)
        for model in models:
            self._call_seconds.labels(model)
            for kind in ERROR_KINDS:
                self._errors.labels(model, kind)
            for purpose in PURPOSES:
                self._cost.labels(model, purpose)
                for status in get_args(AttemptStatus):
                    self._calls.labels(model, purpose, status)
                for direction in ("input", "output"):
                    self._tokens.labels(model, purpose, direction)

    # --- events -------------------------------------------------------------------

    def call_finished(self, event: CallFinished) -> None:
        record = event.record
        self._calls.labels(record.model, record.purpose, record.status).inc()
        self._call_seconds.labels(record.model).observe(record.latency_ms / 1000)
        self._cost.labels(record.model, record.purpose).inc(record.cost_micro_usd / 1_000_000)
        if record.error_kind is not None:
            self._errors.labels(record.model, record.error_kind).inc()
        for direction, tokens in (("input", record.input_tokens), ("output", record.output_tokens)):
            self._tokens.labels(record.model, record.purpose, direction).inc(tokens or 0)

    def quota_refused(self, event: QuotaRefused) -> None:
        self._refusals.labels(event.purpose, event.scope).inc()

    def usage_not_stored(self, event: UsageNotStored) -> None:
        self._lost.inc()

    def question_finished(self, event: QuestionFinished) -> None:
        self._questions.labels(event.purpose, event.status).inc()
        if event.fallback_used:
            self._fallbacks.labels(event.purpose).inc()
        if event.request_id is not None:
            self._question_seconds.labels(event.purpose).observe(event.seconds)

    def request_finished(self, event: RequestFinished) -> None:
        self._requests.labels(event.route, event.method, str(event.status)).inc()
        self._request_seconds.labels(event.route, event.method).observe(event.seconds)

    # --- the page -------------------------------------------------------------------

    def show_month(self, budget: "MonthBudget | None") -> None:
        """Set the spend of the month; None when the usage store does not work."""
        self._store_up.set(0 if budget is None else 1)
        unknown = float("nan")  # not the last value: it would look like a fresh one
        self._month_cost.set(unknown if budget is None else budget.spent_micro_usd / 1_000_000)
        self._month_limit.set(unknown if budget is None else budget.limit_micro_usd / 1_000_000)

    def render(self, accept: str) -> tuple[bytes, str]:
        """The page and its content type, in the format that the reader accepts."""
        encoder, content_type = choose_encoder(accept)
        return encoder(self.registry), content_type
