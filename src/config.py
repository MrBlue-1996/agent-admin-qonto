from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

_PROJECT_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(_PROJECT_ROOT / ".env"), env_file_encoding="utf-8", extra="ignore")

    environment: Literal["development", "production"] = "development"
    log_level: str = "INFO"

    database_url: str = "postgresql+asyncpg://agent_qonto:agent_qonto@localhost:5432/agent_qonto"
    redis_url: str = "redis://localhost:6379/0"
    telegram_bot_token: str = ""
    telegram_bot_username: str = ""
    telegram_webhook_secret: str = ""
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    webhook_base_url: str = ""
    railway_template_url: str = ""
    dashboard_base_url: str = ""
    # Email — utilisé pour le fallback magic link sur la page login dashboard.
    # Si non configuré, le sender retombe en mode "log-only" : le lien est juste
    # logué côté serveur, pas envoyé. Pratique en dev et avant de finaliser le
    # setup DNS du sender en prod.
    resend_api_key: str = ""
    email_from_address: str = ""


settings = Settings()


REQUIRED_PRODUCTION_FIELDS = (
    "telegram_bot_token",
    "telegram_webhook_secret",
    "anthropic_api_key",
    "openai_api_key",
    "stripe_secret_key",
    "stripe_webhook_secret",
    "webhook_base_url",
    "railway_template_url",
    "dashboard_base_url",
)


def require_production_config() -> None:
    """Raise if any required env var is missing when ENVIRONMENT=production."""
    if settings.environment != "production":
        return
    missing = [f.upper() for f in REQUIRED_PRODUCTION_FIELDS if not getattr(settings, f)]
    if missing:
        raise RuntimeError("Missing required environment variables for production: " + ", ".join(missing))
