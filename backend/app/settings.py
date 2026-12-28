from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    """What the worker of the import jobs needs, from the environment or backend/.env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    # Without it the API runs, but refuses imports.
    redis_url: str = ""

    @field_validator("database_url")
    @classmethod
    def use_psycopg(cls, url: str) -> str:
        """docker-compose.yml gives postgresql://..., SQLAlchemy needs the name of the driver."""
        return url.replace("postgresql://", "postgresql+psycopg://", 1)


class Settings(WorkerSettings):
    """All settings of the API. Secrets have no default."""

    jwt_secret: str = Field(min_length=32)
    access_token_minutes: int = Field(default=120, gt=0)
    reset_link_minutes: int = Field(default=60, gt=0)
    invitation_days: int = Field(default=7, gt=0)

    # The same amounts as in config/models.toml of the AI layer and in NFR-14.
    ai_default_quota_usd: float = Field(default=5, ge=0)
    ai_monthly_budget_usd: float = Field(default=100, ge=0)

    web_url: str = "http://localhost:5173"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    # Writes the links with their secret tokens to the log. For development only.
    log_email_links: bool = False

    demo_password: str = ""

    @field_validator("web_url")
    @classmethod
    def no_trailing_slash(cls, url: str) -> str:
        return url.rstrip("/")


@lru_cache
def get_settings() -> Settings:
    return Settings()
