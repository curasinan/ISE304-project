"""Observers for tests: one that writes down what it is told, and one that always fails."""

from typing import Any

from tacticlens_ai.observability.events import Observer

NAMES = (
    "call_started",
    "call_finished",
    "quota_refused",
    "usage_not_stored",
    "question_started",
    "question_finished",
    "request_finished",
)


class Recorder(Observer):
    def __init__(self) -> None:
        self.events: list[tuple[str, Any]] = []

    def __getattribute__(self, name: str) -> Any:
        if name in NAMES:
            return lambda event: self.events.append((name, event))
        return super().__getattribute__(name)

    def names(self) -> list[str]:
        return [name for name, _ in self.events]

    def of(self, name: str) -> list[Any]:
        return [event for seen, event in self.events if seen == name]


class Broken(Observer):
    """A monitor with a fault in every method."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def __getattribute__(self, name: str) -> Any:
        if name in (*NAMES, "close"):
            self.asked.append(name)

            def fail(*event: Any) -> None:
                raise RuntimeError("the text of a question must not get into the log: secret-text")

            return fail
        return super().__getattribute__(name)
