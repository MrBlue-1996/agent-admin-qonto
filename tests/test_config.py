import os
from pathlib import Path

import pytest

from src.config import REQUIRED_PRODUCTION_FIELDS, Settings, require_production_config


def test_env_file_is_absolute_path() -> None:
    env_file = Settings.model_config["env_file"]
    assert os.path.isabs(env_file), f"env_file must be absolute, got {env_file!r}"


def test_env_file_points_to_project_root() -> None:
    project_root = Path(__file__).resolve().parents[1]
    env_file = Path(Settings.model_config["env_file"])
    assert env_file == project_root / ".env"


def test_telegram_webhook_secret_is_required_in_production() -> None:
    # Telegram webhook secret protects /telegram/webhook from forged updates.
    # Missing it in prod must fail-fast at startup, not silently accept anyone.
    assert "telegram_webhook_secret" in REQUIRED_PRODUCTION_FIELDS


def test_require_production_config_raises_when_secret_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.config import settings

    # Fill all required fields except telegram_webhook_secret.
    monkeypatch.setattr(settings, "environment", "production")
    for field in REQUIRED_PRODUCTION_FIELDS:
        monkeypatch.setattr(settings, field, "value")
    monkeypatch.setattr(settings, "telegram_webhook_secret", "")

    with pytest.raises(RuntimeError, match="TELEGRAM_WEBHOOK_SECRET"):
        require_production_config()


def test_require_production_config_passes_when_all_set(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.config import settings

    monkeypatch.setattr(settings, "environment", "production")
    for field in REQUIRED_PRODUCTION_FIELDS:
        monkeypatch.setattr(settings, field, "value")

    # Should not raise.
    require_production_config()


def test_require_production_config_skips_in_development(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.config import settings

    monkeypatch.setattr(settings, "environment", "development")
    monkeypatch.setattr(settings, "telegram_webhook_secret", "")

    # Should not raise even with empty fields.
    require_production_config()
