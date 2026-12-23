"""The monitors of one service, built from its settings."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from tacticlens_ai.observability.events import Observer
from tacticlens_ai.observability.metrics import ServiceMetrics
from tacticlens_ai.observability.tracing import LangfuseTracing, build_tracing

if TYPE_CHECKING:
    from tacticlens_ai.settings import Settings


@dataclass(frozen=True)
class Monitoring:
    metrics: ServiceMetrics
    tracing: LangfuseTracing | None = None  # None: no keys for the tracing service

    @property
    def observers(self) -> tuple[Observer, ...]:
        return (self.metrics,) if self.tracing is None else (self.metrics, self.tracing)


def build_monitoring(settings: "Settings", *, models: Iterable[str]) -> Monitoring:
    return Monitoring(metrics=ServiceMetrics(models), tracing=build_tracing(settings))
