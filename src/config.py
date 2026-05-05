from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Literal["development", "production"] = "development"
    log_level: str = "INFO"

    database_url: str = "postgresql+asyncpg://agent_qonto:agent_qonto@localhost:5432/agent_qonto"
    redis_url: str = "redis://localhost:6379/0"
    telegram_bot_token: str = ""
    telegram_bot_username: str = ""
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    webhook_base_url: str = ""
    railway_template_url: str = ""


settings = Settings()


REQUIRED_PRODUCTION_FIELDS = (
    "telegram_bot_token",
    "anthropic_api_key",
    "openai_api_key",
    "stripe_secret_key",
    "stripe_webhook_secret",
    "webhook_base_url",
    "railway_template_url",
)


def require_production_config() -> None:
    """Raise if any required env var is missing when ENVIRONMENT=production."""
    if settings.environment != "production":
        return
    missing = [f.upper() for f in REQUIRED_PRODUCTION_FIELDS if not getattr(settings, f)]
    if missing:
        raise RuntimeError(
            "Missing required environment variables for production: " + ", ".join(missing)
        )
