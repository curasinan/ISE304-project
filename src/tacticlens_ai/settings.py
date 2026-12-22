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
    # Development stand-in for the backend's authentication: a JSON object that maps a
    # bearer token to a user (see docs/contracts.md, section 1).
    dev_auth_tokens: SecretStr | None = Field(default=None, validation_alias="DEV_AUTH_TOKENS")
    gateway_config: Path = Field(
        default=Path("config/models.toml"), validation_alias="TACTICLENS_GATEWAY_CONFIG"
    )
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

    @field_validator("anthropic_api_key", "dev_auth_tokens", mode="before")
    @classmethod
    def _empty_means_not_set(cls, value: object) -> object:
        # A secret that is only white space is not a secret.
        if isinstance(value, str) and not value.strip():
            return None
        return value
