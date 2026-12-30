"""Application configuration via environment variables."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for PR-Guardian."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    llm_provider: str = "mock"  # "mock" or "openai"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com/v1"

    github_token: str = ""
    github_webhook_secret: str = ""
    github_api_base_url: str = "https://api.github.com"

    checkpoint_db_path: str = "pr_guardian.db"
    max_diff_chars: int = 24000
    log_level: str = "INFO"


def get_settings() -> Settings:
    """Return a fresh Settings instance."""
    return Settings()
