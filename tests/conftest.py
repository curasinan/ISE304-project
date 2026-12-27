"""No test under tests/ touches the network: any attempt fails the test."""

import socket
from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    attempts: list[str] = []
    connect = socket.socket.connect

    def refuse(*args: object, **kwargs: object) -> None:
        attempts.append(repr(args[-1]) if args else "?")
        raise OSError("network access is blocked in the tests")

    def connect_to_a_file_only(self: socket.socket, address: str) -> None:
        # A Unix socket is a file on this computer; the evaluation talks over one.
        if self.family == socket.AF_UNIX:
            connect(self, address)
        else:
            refuse(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect_to_a_file_only)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    yield attempts
    assert attempts == [], f"a test tried to open a network connection: {attempts}"
