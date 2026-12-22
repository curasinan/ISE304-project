"""LiteLLM must be usable from unit tests under this suite's rules.

Every gateway unit test will call LiteLLM with a mocked response. That only works
if such a call opens no network connection and raises no warning (the suite turns
warnings into errors). If this test breaks after a deliberate LiteLLM upgrade,
all gateway unit tests would break with it.
"""

import socket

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
