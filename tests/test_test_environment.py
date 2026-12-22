"""Unit tests must not see provider keys or endpoints from the developer's machine.

A real key in the environment would let a unit test make a paid call by accident,
and a custom provider base URL would silently change where a client connects.
The key can arrive two ways: from the shell, and from the project's ``.env``
file, which LiteLLM loads by itself when it is imported.

Not covered: code that reads ``.env`` without ``load_dotenv()``, for example
``dotenv_values()`` or the ``env_file`` setting of pydantic-settings. Tests of such
code must switch that off themselves.
"""

import os
from pathlib import Path

import dotenv

from support.environment import scrub_provider_environment

PROVIDER_PREFIXES = ("ANTHROPIC_", "LANGFUSE_", "LITELLM_", "OLLAMA_", "OPENAI_")

# What the guard sets on purpose, and why:
GUARD_SETTINGS = {
    "LITELLM_LOCAL_MODEL_COST_MAP": "True",  # bundled price table, no download
    "LITELLM_OFFLINE_MODE": "true",  # none of LiteLLM's own downloads
    "LITELLM_MODE": "PRODUCTION",  # LiteLLM does not load .env on import
    "PYTHON_DOTENV_DISABLED": "1",  # python-dotenv's load_dotenv() does nothing
}

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def test_tr10_scrub_removes_provider_settings_and_keeps_everything_else() -> None:
    environ = {
        "ANTHROPIC_API_KEY": "placeholder-not-a-real-key",
        "ANTHROPIC_BASE_URL": "https://proxy.invalid",
        "LANGFUSE_SECRET_KEY": "placeholder",
        "OLLAMA_API_BASE": "http://ollama.invalid:11434",
        "OPENAI_API_KEY": "placeholder",
        "LITELLM_LOG": "DEBUG",
        "LITELLM_MODE": "DEV",
        "PATH": "/usr/bin",
        "HOME": "/home/someone",
    }

    scrub_provider_environment(environ)

    assert environ == {"PATH": "/usr/bin", "HOME": "/home/someone", **GUARD_SETTINGS}


def test_tr10_test_session_environment_is_scrubbed() -> None:
    leaked = sorted(
        name
        for name in os.environ
        if name.startswith(PROVIDER_PREFIXES) and name not in GUARD_SETTINGS
    )

    assert leaked == []
    assert {name: os.environ.get(name) for name in GUARD_SETTINGS} == GUARD_SETTINGS


def test_tr10_dotenv_file_is_not_loaded_into_the_test_process(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("TACTICLENS_DOTENV_PROBE=placeholder-from-dotenv-file\n", encoding="utf-8")

    loaded = dotenv.load_dotenv(env_file)

    assert loaded is False
    assert "TACTICLENS_DOTENV_PROBE" not in os.environ


def test_tr10_guard_is_installed_at_the_repository_root() -> None:
    # A conftest.py in tests/ would not be loaded for a test file elsewhere in the repository.
    root_conftest = REPOSITORY_ROOT / "conftest.py"

    assert "scrub_provider_environment(os.environ)" in root_conftest.read_text(encoding="utf-8")


def test_tr10_scrub_removes_every_setting_of_the_service_too() -> None:
    # A shell or an IDE that exports the developer's .env must not change a test run.
    from tacticlens_ai.settings import Settings

    names = [field.validation_alias for field in Settings.model_fields.values()]
    assert "DEV_AUTH_TOKENS" in names
    environ = dict.fromkeys(names, "placeholder") | {"HOME": "/home/someone"}

    scrub_provider_environment(environ)

    assert environ == {"HOME": "/home/someone", **GUARD_SETTINGS}
