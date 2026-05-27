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

    # Qonto OAuth / API — clé de chiffrement (Fernet) des tokens OAuth au repos.
    # Générer : python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
    qonto_encryption_key: str = ""
    # URLs Qonto. Défauts = production ; surchargées par .env en bac à sable :
    #   API      sandbox = https://thirdparty-sandbox.staging.qonto.co
    #   OAuth    sandbox = https://oauth-sandbox.staging.qonto.co/oauth2/{auth,token}
    qonto_api_base: str = "https://thirdparty.qonto.com"
    qonto_oauth_authorize_url: str = "https://oauth.qonto.com/oauth2/auth"
    qonto_oauth_token_url: str = "https://oauth.qonto.com/oauth2/token"
    qonto_oauth_client_id: str = ""
    qonto_oauth_client_secret: str = ""
    qonto_oauth_redirect_uri: str = ""
    # Jeton de staging Qonto : requis uniquement en bac à sable, vide en prod.
    # Sa présence déclenche l'en-tête X-Qonto-Staging-Token sur chaque appel.
    qonto_staging_token: str = ""
    # Scopes non-sensibles uniquement (pas d'organization.read → pas de PSD2).
    qonto_oauth_scopes: str = (
        "client_invoices.read client_invoice.write client.read client.write "
        "product.read product.write offline_access"
    )

    # Dashboard admin (vue conso tokens). Auth dédiée par email + mot de passe,
    # indépendante des comptes clients. Si l'un des deux est vide, le login
    # admin est impossible (sécurité par défaut).
    # `admin_password_hash` doit être au format produit par
    # `python scripts/admin_password.py <mot-de-passe>` :
    #   `scrypt$<n>$<r>$<p>$<salt_b64>$<hash_b64>`
    admin_email: str = ""
    admin_password_hash: str = ""

    # Taux de change USD → EUR utilisé pour afficher le coût LLM en €.
    # Volontairement statique : pas d'appel à un service de change pour un
    # KPI interne. À ajuster manuellement si l'écart devient gênant.
    eur_usd_rate: float = 0.92

    # Early bird promo : coupon Stripe appliqué aux N premiers tenants Solo.
    # Laisser vide pour désactiver la promo.
    stripe_early_bird_coupon: str = ""
    early_bird_max: int = 10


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
    # OAuth Qonto : sans clé de chiffrement ni identifiants, le parcours OAuth
    # ne peut pas tourner — on refuse de démarrer en prod plutôt qu'échouer plus tard.
    "qonto_encryption_key",
    "qonto_oauth_client_id",
    "qonto_oauth_client_secret",
    "qonto_oauth_redirect_uri",
)


def require_production_config() -> None:
    """Raise if any required env var is missing when ENVIRONMENT=production."""
    if settings.environment != "production":
        return
    missing = [f.upper() for f in REQUIRED_PRODUCTION_FIELDS if not getattr(settings, f)]
    if missing:
        raise RuntimeError("Missing required environment variables for production: " + ", ".join(missing))
