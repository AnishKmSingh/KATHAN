"""Application configuration.

All settings come from environment variables, optionally loaded from the
single `.env` file at the project root. No secrets live in source code.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

# backend/app/core/config.py -> parents[3] is the project root (KATHAN/)
PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",  # the shared .env also holds frontend (VITE_*) variables
    )

    app_name: str = "KATHAN"
    app_env: str = "development"

    # Comma-separated list of browser origins allowed to call the API.
    cors_origins: str = "http://localhost:5173"

    # ---- Security / session ----
    secret_key: SecretStr = SecretStr("")  # REQUIRED outside tests: signs session tokens
    access_token_minutes: int = 12 * 60

    # ---- Email one-time codes (sign-up / sign-in) ----
    # Any SMTP server works; for Gmail use smtp.gmail.com, port 587, and a Google "App Password".
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from_email: str = ""  # defaults to SMTP_USERNAME
    smtp_from_name: str = "KATHAN"
    allowed_email_domains: str = ""  # comma-separated; empty = any email may create an account
    otp_expiry_minutes: int = 5
    otp_max_attempts: int = 5
    otp_resend_seconds: int = 60

    # ---- Case deletion: days a deleted case stays restorable before it can be erased ----
    case_retention_days: int = Field(default=30, ge=0)

    # ---- PostgreSQL ----
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "kathan_db"
    postgres_user: str = "kathan_user"
    postgres_password: SecretStr = SecretStr("")

    # ---- File storage (original files are never served publicly) ----
    storage_dir: Path = PROJECT_ROOT / "storage"
    sample_data_dir: Path = PROJECT_ROOT / "sample_data"
    max_upload_mb: int = 25

    # ---- AI claim extraction ----
    llm_provider: Literal["none", "openai", "gemini"] = "none"
    openai_api_key: SecretStr = SecretStr("")
    openai_model: str = "gpt-4.1-mini"
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-2.5-flash"
    llm_timeout_seconds: int = 60

    # ---- Speech-to-text (audio / video statements) ----
    stt_provider: Literal["none", "openai"] = "none"
    openai_stt_model: str = "whisper-1"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def database_url(self) -> URL:
        """SQLAlchemy connection URL (built safely, special characters are escaped)."""
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )

    @property
    def llm_configured(self) -> bool:
        if self.llm_provider == "openai":
            return bool(self.openai_api_key.get_secret_value())
        if self.llm_provider == "gemini":
            return bool(self.gemini_api_key.get_secret_value())
        return False

    @property
    def email_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_username and self.smtp_password.get_secret_value())

    @property
    def allowed_email_domain_list(self) -> list[str]:
        return [d.strip().lower().lstrip("@") for d in self.allowed_email_domains.split(",") if d.strip()]

    @property
    def email_sender(self) -> str:
        return self.smtp_from_email or self.smtp_username

    @property
    def stt_configured(self) -> bool:
        return self.stt_provider == "openai" and bool(self.openai_api_key.get_secret_value())


@lru_cache
def get_settings() -> Settings:
    """Return the settings, read once and reused."""
    return Settings()
