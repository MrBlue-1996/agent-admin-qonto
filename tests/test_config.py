import os
from pathlib import Path

from src.config import Settings


def test_env_file_is_absolute_path() -> None:
    env_file = Settings.model_config["env_file"]
    assert os.path.isabs(env_file), f"env_file must be absolute, got {env_file!r}"


def test_env_file_points_to_project_root() -> None:
    project_root = Path(__file__).resolve().parents[1]
    env_file = Path(Settings.model_config["env_file"])
    assert env_file == project_root / ".env"
