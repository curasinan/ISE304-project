"""The monitors of one service, built from its settings."""

from collections.abc import Iterable
from dataclasses import dataclass

from tacticlens_ai.observability.events import Observer
from tacticlens_ai.observability.metrics import ServiceMetrics


@dataclass(frozen=True)
class Monitoring:
    metrics: ServiceMetrics
    tracing: Observer | None = None  # None: no keys for the tracing service

    @property
    def observers(self) -> tuple[Observer, ...]:
        return (self.metrics,) if self.tracing is None else (self.metrics, self.tracing)


def build_monitoring(models: Iterable[str]) -> Monitoring:
    return Monitoring(metrics=ServiceMetrics(models))
