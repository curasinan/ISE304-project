"""Keeps provider credentials and endpoints out of the test process."""

from collections.abc import MutableMapping


def scrub_provider_environment(environ: MutableMapping[str, str]) -> None:
    """Not implemented yet."""
