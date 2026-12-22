"""Unit tests must not see provider keys or endpoints from the developer's shell.

A real key in the environment would let a unit test make a paid call by accident,
and a custom provider base URL would silently change where a client connects.
"""

import os

from support.environment import scrub_provider_environment

PROVIDER_PREFIXES = ("ANTHROPIC_", "LANGFUSE_", "LITELLM_", "OLLAMA_", "OPENAI_")


def test_tr10_scrub_removes_provider_settings_and_keeps_everything_else() -> None:
    environ = {
        "ANTHROPIC_API_KEY": "placeholder-not-a-real-key",
        "ANTHROPIC_BASE_URL": "https://proxy.invalid",
        "LANGFUSE_SECRET_KEY": "placeholder",
        "OLLAMA_API_BASE": "http://ollama.invalid:11434",
        "OPENAI_API_KEY": "placeholder",
        "LITELLM_LOG": "DEBUG",
        "PATH": "/usr/bin",
        "HOME": "/home/someone",
    }

    scrub_provider_environment(environ)

    assert environ == {
        "PATH": "/usr/bin",
        "HOME": "/home/someone",
        "LITELLM_LOCAL_MODEL_COST_MAP": "True",
    }


def test_tr10_test_session_environment_is_scrubbed() -> None:
    leaked = sorted(
        name
        for name in os.environ
        if name.startswith(PROVIDER_PREFIXES) and name != "LITELLM_LOCAL_MODEL_COST_MAP"
    )

    assert leaked == []
    assert os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] == "True"
