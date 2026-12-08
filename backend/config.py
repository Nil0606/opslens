"""Application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Provider-neutral configuration for OpsLens."""

    llm_provider: str = "mock"
    llm_api_key: str = ""
    llm_model: str = ""
    database_url: str = f"sqlite:///{PROJECT_ROOT / 'opslens.db'}"
    api_base_url: str = "http://localhost:8000"
    data_dir: Path = PROJECT_ROOT / "data"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()

