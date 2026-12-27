"""Settings of the service. Values come from the environment or from ``.env``.

Secrets exist only here and in ``.env``; they are ``SecretStr`` so that they do
not show up when the settings are printed or logged.
"""

from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # "NAME=" as in .env.example is the same as no value at all, for a path too.
        env_ignore_empty=True,
    )

    # Claude API key. Without it every call to Claude fails as an authentication error
    # and, where a fallback is allowed, the local model answers.
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    # Address of the backend, which knows who a token belongs to (docs/contracts.md, section 1).
    backend_url: str | None = Field(
        default=None, pattern=r"^https?://", validation_alias="TACTICLENS_BACKEND_URL"
    )
    # Development stand-in for a service without the backend: a JSON object that maps a
    # bearer token to a user.
    dev_auth_tokens: SecretStr | None = Field(default=None, validation_alias="DEV_AUTH_TOKENS")
    gateway_config: Path = Field(
        default=Path("config/models.toml"), validation_alias="TACTICLENS_GATEWAY_CONFIG"
    )
    # The database of the backend, for the usage records and the quotas (docs/contracts.md,
    # section 2). Without it they are in the SQLite file below.
    database_url: SecretStr | None = Field(default=None, validation_alias="TACTICLENS_DATABASE_URL")
    usage_db: Path = Field(
        default=Path("data/usage.sqlite3"), validation_alias="TACTICLENS_USAGE_DB"
    )
    # Limits and prompt of the analyst assistant.
    assistant_config: Path = Field(
        default=Path("config/assistant.toml"), validation_alias="TACTICLENS_ASSISTANT_CONFIG"
    )
    # Where the assistant's tools read match statistics from: "module:Class" of a
    # MetricsProvider (docs/contracts.md, section 3). The default returns fixed sample data.
    metrics_provider: str = Field(
        default="tacticlens_ai.tools.fake:FakeMetricsProvider",
        validation_alias="TACTICLENS_METRICS_PROVIDER",
    )

    # Replaces the address of the models that run in Ollama (config/models.toml has the
    # default): in a container, "localhost" is the container itself.
    ollama_url: str | None = Field(
        default=None, pattern=r"^https?://", validation_alias="TACTICLENS_OLLAMA_URL"
    )

    # Tracing with Langfuse. It is off unless both keys are set.
    langfuse_public_key: SecretStr | None = Field(
        default=None, validation_alias="LANGFUSE_PUBLIC_KEY"
    )
    langfuse_secret_key: SecretStr | None = Field(
        default=None, validation_alias="LANGFUSE_SECRET_KEY"
    )
    # Keys belong to one region; the default is the region in the EU.
    langfuse_base_url: str = Field(
        default="https://cloud.langfuse.com",
        pattern=r"^https?://",
        validation_alias="LANGFUSE_BASE_URL",
    )
    # The rule of Langfuse for these names. The SDK does not enforce it here.
    langfuse_environment: str = Field(
        default="development",
        pattern=r"^[a-z0-9_-]+$",
        max_length=40,
        validation_alias="LANGFUSE_TRACING_ENVIRONMENT",
    )

    # False: traces without questions, answers, prompts and tool results.
    trace_content: bool = Field(default=True, validation_alias="TACTICLENS_TRACE_CONTENT")

    @field_validator("langfuse_environment")
    @classmethod
    def _not_reserved(cls, value: str) -> str:
        if value.startswith("langfuse"):
            raise ValueError('a name that starts with "langfuse" is reserved')
        return value

    @field_validator(
        "anthropic_api_key",
        "dev_auth_tokens",
        "database_url",
        "langfuse_public_key",
        "langfuse_secret_key",
        mode="before",
    )
    @classmethod
    def _empty_means_not_set(cls, value: object) -> object:
        # A secret that is only white space is not a secret.
        if isinstance(value, str) and not value.strip():
            return None
        return value
