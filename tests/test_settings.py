"""Settings come from the environment or from ``.env``; secrets never show in text output."""

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from tacticlens_ai.gateway import Gateway, build_gateway
from tacticlens_ai.settings import Settings

ROOT = Path(__file__).parents[1]


def settings(**values: object) -> Settings:
    # ``_env_file=None``: a developer's own ``.env`` must not leak into a test.
    return Settings(_env_file=None, **values)


def test_without_any_configuration_the_settings_have_safe_defaults() -> None:
    s = settings()

    assert s.anthropic_api_key is None
    assert s.dev_auth_tokens is None
    assert s.gateway_config == Path("config/models.toml")
    assert s.usage_db == Path("data/usage.sqlite3")
    assert s.assistant_config == Path("config/assistant.toml")
    assert s.metrics_provider == "tacticlens_ai.tools.fake:FakeMetricsProvider"


def test_secrets_do_not_appear_in_the_text_form_of_the_settings() -> None:
    s = settings(ANTHROPIC_API_KEY="sk-ant-unit-test-1234", DEV_AUTH_TOKENS='{"zq-token-1": {}}')

    assert "sk-ant-unit-test-1234" not in repr(s)
    assert "sk-lf-zq" not in repr(settings(LANGFUSE_SECRET_KEY="sk-lf-zq"))  # noqa: S106
    assert "zq-token-1" not in repr(s)
    assert "zq-token-1" not in s.model_dump_json()
    assert "sk-ant-unit-test-1234" not in s.model_dump_json()
    assert s.anthropic_api_key.get_secret_value() == "sk-ant-unit-test-1234"


def test_an_empty_value_as_in_the_example_file_means_not_set() -> None:
    s = settings(ANTHROPIC_API_KEY="", DEV_AUTH_TOKENS="  ")

    assert s.anthropic_api_key is None
    assert s.dev_auth_tokens is None


NAMES = (
    "ANTHROPIC_API_KEY",
    "TACTICLENS_BACKEND_URL",
    "DEV_AUTH_TOKENS",
    "TACTICLENS_GATEWAY_CONFIG",
    "TACTICLENS_DATABASE_URL",
    "TACTICLENS_USAGE_DB",
    "TACTICLENS_ASSISTANT_CONFIG",
    "TACTICLENS_METRICS_PROVIDER",
    "LANGFUSE_PUBLIC_KEY",
    "LANGFUSE_SECRET_KEY",
    "LANGFUSE_BASE_URL",
    "LANGFUSE_TRACING_ENVIRONMENT",
    "TACTICLENS_TRACE_CONTENT",
    "TACTICLENS_OLLAMA_URL",
)


def assert_defaults(s: Settings) -> None:
    assert s.langfuse_public_key is None
    assert s.langfuse_secret_key is None
    assert s.langfuse_base_url == "https://cloud.langfuse.com"  # the region in the EU
    assert s.langfuse_environment == "development"
    assert s.trace_content is True
    assert s.ollama_url is None
    assert s.anthropic_api_key is None
    assert s.dev_auth_tokens is None
    assert s.gateway_config == Path("config/models.toml")
    assert s.usage_db == Path("data/usage.sqlite3")
    assert s.assistant_config == Path("config/assistant.toml")
    assert s.metrics_provider == "tacticlens_ai.tools.fake:FakeMetricsProvider"


def test_a_copy_of_the_example_file_gives_the_defaults(tmp_path: Path) -> None:
    # README: copy .env.example to .env and fill in what is needed. The optional lines
    # stay as they are, and an empty line must not become an empty path.
    copy = tmp_path / "copied.env"
    copy.write_text((ROOT / ".env.example").read_text(encoding="utf-8"), encoding="utf-8")

    assert_defaults(Settings(_env_file=copy))


def test_an_empty_variable_in_the_environment_means_not_set(monkeypatch) -> None:
    for name in NAMES:
        monkeypatch.setenv(name, "")

    assert_defaults(settings())


def test_only_the_documented_names_are_settings(monkeypatch) -> None:
    # Another service in the same environment may have a variable called USAGE_DB.
    monkeypatch.setenv("USAGE_DB", "/srv/backend/analytics.db")
    monkeypatch.setenv("GATEWAY_CONFIG", "/srv/backend/gateway.yaml")
    monkeypatch.setenv("usage_db", "/srv/backend/lower.db")
    monkeypatch.setenv("METRICS_PROVIDER", "backend.metrics:Provider")
    monkeypatch.setenv("ASSISTANT_CONFIG", "/srv/backend/assistant.toml")

    assert_defaults(settings())


def test_settings_are_read_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("TACTICLENS_USAGE_DB", "/var/lib/tacticlens/usage.sqlite3")
    monkeypatch.setenv("TACTICLENS_GATEWAY_CONFIG", "/etc/tacticlens/models.toml")
    monkeypatch.setenv("TACTICLENS_ASSISTANT_CONFIG", "/etc/tacticlens/assistant.toml")
    monkeypatch.setenv("TACTICLENS_METRICS_PROVIDER", "tacticlens_backend.tools:Provider")

    s = settings()

    assert s.usage_db == Path("/var/lib/tacticlens/usage.sqlite3")
    assert s.gateway_config == Path("/etc/tacticlens/models.toml")
    assert s.assistant_config == Path("/etc/tacticlens/assistant.toml")
    assert s.metrics_provider == "tacticlens_backend.tools:Provider"


def test_the_example_file_lists_every_setting_and_holds_no_value() -> None:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assignments = dict(line.split("=", 1) for line in lines if re.match(r"^[A-Z_]+=", line))

    assert set(assignments) == {field.validation_alias for field in Settings.model_fields.values()}
    assert set(assignments) == set(NAMES)
    assert all(value == "" for value in assignments.values())


def test_the_local_data_directory_is_not_committed() -> None:
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()

    assert "data/" in ignored
    assert ".env" in ignored


def test_a_gateway_can_be_built_from_the_settings_without_a_key_or_a_network(
    tmp_path: Path,
) -> None:
    s = settings(
        TACTICLENS_GATEWAY_CONFIG=ROOT / "config" / "models.toml",
        TACTICLENS_USAGE_DB=tmp_path / "usage.sqlite3",
    )

    gateway = build_gateway(s)

    assert isinstance(gateway, Gateway)


def test_the_address_of_ollama_can_come_from_the_environment(tmp_path: Path) -> None:
    # In a container "localhost" is the container itself.
    s = settings(
        TACTICLENS_GATEWAY_CONFIG=ROOT / "config" / "models.toml",
        TACTICLENS_USAGE_DB=tmp_path / "usage.sqlite3",
        TACTICLENS_OLLAMA_URL="http://ollama:11434",
    )

    models = build_gateway(s).config.models

    assert models["local"].api_base == "http://ollama:11434"
    # The key for Claude never goes to that address.
    assert models["primary"].api_base == "https://api.anthropic.com"
    assert models["cheap"].api_base == "https://api.anthropic.com"


def test_an_address_of_ollama_that_is_no_address_stops_the_start() -> None:
    with pytest.raises(ValidationError, match="TACTICLENS_OLLAMA_URL"):
        settings(TACTICLENS_OLLAMA_URL="ollama:11434")
