"""LiteLLM must be usable from unit tests under this suite's rules.

The gateway unit tests will call LiteLLM with a mocked response. That only works
if such a call opens no network connection and raises no warning (the suite turns
warnings into errors). This is checked here for the Anthropic model only.

Not covered, and work for the gateway section: a mocked call to an ``ollama/...``
model asks the local Ollama server (127.0.0.1:11434) for model information while
LiteLLM computes the cost, unless the model is registered with LiteLLM first.
"""

import socket
import warnings

import litellm
import pytest


def test_tr15_mocked_litellm_call_opens_no_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts: list[str] = []

    def refuse(*args: object, **kwargs: object) -> None:
        attempts.append(repr(args[-2:]))
        raise OSError("unit tests must not open network connections")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)

    response = litellm.completion(
        model="anthropic/claude-haiku-5-5",
        messages=[{"role": "user", "content": "ping"}],
        mock_response="pong",
    )

    assert response.choices[0].message.content == "pong"
    assert attempts == []


def test_tr15_a_warning_is_an_error_in_the_test_run() -> None:
    with pytest.raises(UserWarning, match="probe"):
        warnings.warn("probe", UserWarning, stacklevel=1)
