"""The guard in conftest.py: it lets a test reach a file, and nothing on a network."""

import socket

import pytest


@pytest.mark.parametrize(
    ("family", "address"),
    [(socket.AF_INET, ("127.0.0.1", 9)), (socket.AF_INET6, ("::1", 9))],
)
def test_a_connection_to_a_network_address_is_refused_and_noted(
    no_network: list[str], family: int, address: tuple[str, int]
) -> None:
    with socket.socket(family) as connection:
        with pytest.raises(OSError, match="blocked in the tests"):
            connection.connect(address)
        with pytest.raises(OSError, match="blocked in the tests"):
            connection.connect_ex(address)
    with pytest.raises(OSError, match="blocked in the tests"):
        socket.getaddrinfo("example.invalid", 443)
    assert len(no_network) == 3
    no_network.clear()  # noted on purpose here
