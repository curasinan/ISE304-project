"""Logs as one JSON object a line, for a service that runs in a container."""

import json
import logging
import logging.config
from pathlib import Path

import pytest

from support.assistant_factory import OWN_METRICS, QUESTION, asks_for, make_assistant, says
from support.assistant_factory import ask as ask_assistant
from support.fake_llm import PRIMARY
from tacticlens_ai.observability.logs import JsonFormatter

ROOT = Path(__file__).parents[2]


def as_json(record: logging.LogRecord) -> dict[str, object]:
    line = JsonFormatter().format(record)
    assert "\n" not in line
    return json.loads(line)


async def test_a_log_line_carries_the_fields_of_the_record(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), says("A PPDA of 9.8.")]})
    with caplog.at_level(logging.INFO, logger="tacticlens_ai.assistant"):
        answer = await ask_assistant(rig)

    line = as_json(caplog.records[-1])

    assert line["level"] == "INFO"
    assert line["logger"] == "tacticlens_ai.assistant"
    assert line["request_id"] == answer.request_id
    assert line["status"] == "answered"
    assert line["tools"] == ["team_metrics"]
    assert str(line["time"]).endswith("+00:00")


async def test_ob08_the_log_of_a_question_holds_none_of_its_texts(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), says("A PPDA of 9.8.")]})
    with caplog.at_level(logging.DEBUG, logger="tacticlens_ai"):
        await ask_assistant(rig)

    page = "\n".join(JsonFormatter().format(record) for record in caplog.records)
    assert caplog.records
    # The whole answer: "9.8" alone is in the time of a line now and then (...:19.812).
    for text in (QUESTION, "A PPDA of 9.8", rig.service.config.system_prompt):
        assert text not in page


def test_an_error_keeps_its_traceback_on_the_same_line() -> None:
    try:
        raise RuntimeError("broken")
    except RuntimeError as error:
        record = logging.LogRecord("x", logging.ERROR, "f", 1, "failed: %s", ("ü",), None)
        record.exc_info = (type(error), error, error.__traceback__)

    line = as_json(record)

    assert line["message"] == "failed: ü"
    assert "RuntimeError: broken" in str(line["exception"])


def test_a_field_that_is_no_json_does_not_break_the_log() -> None:
    record = logging.LogRecord("x", logging.INFO, "f", 1, "m", None, None)
    record.path = Path("/tmp/x")  # noqa: S108

    assert as_json(record)["path"] == "/tmp/x"  # noqa: S108


def test_a_mark_that_litellm_puts_on_a_record_is_left_out() -> None:
    # Importing LiteLLM adds a filter to the loggers of other libraries, uvicorn included.
    import litellm  # noqa: F401

    uvicorn = logging.getLogger("uvicorn.error")
    record = uvicorn.makeRecord(uvicorn.name, logging.INFO, "f", 1, "m", (), None)
    assert uvicorn.filter(record)
    assert any(name.startswith("litellm_") for name in vars(record))

    assert set(as_json(record)) == {"time", "level", "logger", "message"}


def test_the_configuration_for_the_container_can_be_loaded() -> None:
    # The file that uvicorn gets with --log-config. Applied by its own reader, on loggers
    # that are put back afterwards.
    config = json.loads((ROOT / "config/logging.json").read_text("utf-8"))
    names = ["", *config["loggers"]]
    before = {
        n: (
            logging.getLogger(n).handlers[:],
            logging.getLogger(n).level,
            logging.getLogger(n).propagate,
        )
        for n in names
    }
    try:
        logging.config.dictConfig(config)
        assert logging.getLogger("tacticlens_ai.assistant").isEnabledFor(logging.INFO)
        (handler,) = logging.getLogger().handlers
        assert isinstance(handler.formatter, JsonFormatter)
    finally:
        for name, (handlers, level, propagate) in before.items():
            logger = logging.getLogger(name)
            logger.handlers, logger.propagate = handlers, propagate
            logger.setLevel(level)
