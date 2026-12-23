"""The Langfuse service as the tests need it: traces go to a list, prompts to a dictionary.

The real SDK runs, with its own background threads. Only the two places where it would
use the network are replaced: the exporter of the traces and the transport of its HTTP
client.
"""

import itertools
import json
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from typing import Any
from unittest.mock import patch

import httpx
from langfuse import Langfuse
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from tacticlens_ai.observability.tracing import LangfuseTracing, build_tracing
from tacticlens_ai.settings import Settings

SECRET = "sk-lf-unit-test-not-a-real-key"  # noqa: S105
# The SDK keeps one client for each public key for as long as the process lives.
_keys = (f"pk-lf-unit-test-{number}" for number in itertools.count())


class BrokenExporter(InMemorySpanExporter):
    """The tracing service cannot be reached."""

    def export(self, spans: Any) -> SpanExportResult:
        raise ConnectionError("no route to the tracing service")


class PromptServer:
    """The prompt endpoints of Langfuse, version numbers and labels included."""

    def __init__(self) -> None:
        self.versions: list[dict[str, Any]] = []
        self.requests: list[httpx.Request] = []
        self.down = False
        self.answers = threading.Event()  # cleared: the service takes the question and waits
        self.answers.set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.answers.wait(timeout=10)
        if self.down:
            return httpx.Response(403, json={"message": "no access"})
        if request.method == "POST":
            sent = json.loads(request.content)
            for version in self.versions:
                version["labels"] = [x for x in version["labels"] if x not in sent["labels"]]
            self.versions.append(
                {
                    "name": sent["name"],
                    "type": "text",
                    "prompt": sent["prompt"],
                    "labels": list(sent["labels"]),
                    "tags": [],
                    "config": {},
                    "version": len(self.versions) + 1,
                    "commitMessage": sent.get("commitMessage"),
                }
            )
            return httpx.Response(201, json=self.versions[-1])
        if request.method == "PATCH":  # .../prompts/<name>/versions/<version>
            changed = self.versions[int(request.url.path.rsplit("/", 1)[-1]) - 1]
            for label in json.loads(request.content)["newLabels"]:
                for version in self.versions:
                    version["labels"] = [x for x in version["labels"] if x != label]
                changed["labels"].append(label)
            return httpx.Response(200, json=changed)
        name = request.url.path.rsplit("/", 1)[-1]
        label = request.url.params.get("label", "production")
        for version in self.versions:
            if version["name"] == name and label in version["labels"]:
                return httpx.Response(200, json=version)
        return httpx.Response(404, json={"error": "LangfuseNotFoundError", "message": "none"})


def keys(**changes: Any) -> Settings:
    values: dict[str, Any] = {"LANGFUSE_PUBLIC_KEY": next(_keys), "LANGFUSE_SECRET_KEY": SECRET}
    values.update(changes)
    return Settings(_env_file=None, **values)


def without_network(
    exporter: InMemorySpanExporter | None = None, prompts: PromptServer | None = None
) -> Callable[..., Langfuse]:
    """The constructor of the SDK with the two parts that would use the network replaced."""
    return partial(
        Langfuse,
        span_exporter=exporter or InMemorySpanExporter(),
        httpx_client=httpx.Client(transport=httpx.MockTransport(prompts or PromptServer())),
    )


@contextmanager
def tracing(
    *,
    exporter: InMemorySpanExporter | None = None,
    prompts: PromptServer | None = None,
    **changes: Any,
) -> Iterator[LangfuseTracing]:
    with patch("langfuse.Langfuse", without_network(exporter, prompts)):
        built = build_tracing(keys(**changes))
    assert built is not None
    try:
        yield built
    finally:
        built.close()


def sent(built: LangfuseTracing, exporter: InMemorySpanExporter) -> list[ReadableSpan]:
    """What has reached the tracing service, oldest first."""
    built.flush()
    return sorted(exporter.get_finished_spans(), key=lambda span: span.start_time)


def everything(spans: list[ReadableSpan]) -> str:
    """All that is in these spans, as one text to search in."""
    return "\n".join(span.to_json() for span in spans)
