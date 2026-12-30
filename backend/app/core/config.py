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

    # ---- Email one-time codes (confirm sign-up, reset a password, sign in without one) ----
    # Any SMTP server works; for Gmail use smtp.gmail.com, port 587, and a Google "App Password".
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from_email: str = ""  # defaults to SMTP_USERNAME
    smtp_from_name: str = "KATHAN"
    # Who may create an account, comma-separated: domains (police.gov.in) and/or full addresses (a@gmail.com).
    # Empty or "*" = anyone. Production refuses to start when it is empty, so that "anyone" is a deliberate choice.
    allowed_email_domains: str = ""
    otp_expiry_minutes: int = 5
    otp_max_attempts: int = 5
    otp_resend_seconds: int = 60
    otp_requests_per_address_hour: int = 30  # per internet address, production only
    # ---- Passwords (after the first sign-up, which is confirmed by email) ----
    password_min_length: int = 10
    login_max_failures: int = 5  # wrong passwords in a row before password sign-in pauses
    login_lock_minutes: int = 15
    login_attempts_per_address_hour: int = 60  # per internet address, production only

    # ---- Permanent deletion: days a case must be kept after it was solved ----
    case_retention_days: int = Field(default=30, ge=0)
    deletion_confirm_minutes: int = Field(default=5, ge=1, le=30)  # time to confirm after the password check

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
    max_photo_mb: int = 5  # person profile photographs
    max_video_mb: int = 2048  # video evidence (CCTV recordings: MP4, MOV, AVI, MKV)
    media_link_minutes: int = 120  # how long a video playback link works

    # ---- AI Video Intelligence (the video-worker service; everything runs locally) ----
    video_models_dir: Path = PROJECT_ROOT / "video_models"  # downloaded model weights
    video_model: str = "yolo26n.pt"  # detector weights; yolo26s.pt is slower and finds more small objects
    video_device: str = "cpu"  # "cpu"; "mps" only when the worker runs directly on a Mac, not in Docker
    video_sample_fps: float = Field(default=5.0, gt=0, le=60)  # frames analysed per second of video
    video_image_size: int = Field(default=960, ge=320, le=1920)  # detector input size; larger finds smaller objects
    video_confidence: float = Field(default=0.1, ge=0.01, le=0.9)  # lowest score passed to the tracker
    video_track_seconds: float = Field(default=3.0, gt=0, le=30)  # how long a hidden object keeps its tracking ID
    video_gap_seconds: float = Field(default=2.0, gt=0, le=60)  # unseen longer than this = a new appearance
    # Stage 2 recognition on vehicles: number plates (open-image-models + RapidOCR) and appearance
    # fingerprints (DINOv2) for target search. Off = stage 1 detection and tracking only.
    video_recognition: bool = True
    video_samples_per_track: int = Field(default=12, ge=1, le=30)  # best crops of each vehicle kept for recognition
    # Moving vehicles: frames taken between two analysed frames as extra plate samples (box interpolated).
    # Off by default: on the drive-by test it cost ~25 % more time and read no more plates (VIDEO_INTELLIGENCE.md 5a).
    video_plate_extra_frames: int = Field(default=0, ge=0, le=5)
    video_plate_ocr_frames: int = Field(default=6, ge=1, le=20)  # most frames OCR'd per vehicle (best plates first)
    video_sample_max_side: int = Field(default=960, ge=320, le=1920)  # vehicle crops kept for recognition, longer side
    # "Find in CCTV" for people registered in a case: faces inside tracked people (YuNet + SFace,
    # OpenCV Zoo). Compared only with the photographs of that case's people. Off = no face indexing.
    video_faces: bool = True
    video_face_fps: float = Field(default=2.0, gt=0, le=10)  # frames per second checked for faces in each track
    video_face_min_px: int = Field(default=24, ge=8, le=200)  # narrower faces (original pixels) are counted, not used
    video_faces_per_track: int = Field(default=5, ge=1, le=20)  # best faces kept per track (size, frontal, sharp)
    video_face_threshold: float = Field(default=0.363, ge=0, le=1)  # SFace's published cosine threshold; below = "weak"
    video_max_attempts: int = 3  # restarts of a job interrupted by a crash before it is marked failed
    video_worker_name: str = ""  # defaults to the host name

    # ---- AI claim extraction ----
    llm_provider: Literal["none", "openai", "gemini"] = "none"
    openai_api_key: SecretStr = SecretStr("")
    openai_model: str = "gpt-4.1-mini"
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-3.5-flash-lite"
    llm_timeout_seconds: int = 240  # a long statement with many claims can take over a minute
    # Ask KATHAN (case chatbot). The AI model receives text results of KATHAN's own lookups, never video, photos or faces.
    # False: only the built-in rules answer (counts and "when does X appear"), and nothing is sent to an AI provider.
    assistant_use_llm: bool = True
    assistant_timeout_seconds: int = 60
    assistant_max_tool_rounds: int = 5

    # ---- Speech-to-text (audio / video statements) ----
    stt_provider: Literal["none", "openai"] = "none"
    openai_stt_model: str = "whisper-1"

    # ---- Sarvam AI: Indian-language statements (speech-to-text in the original script, and translation
    # into English). When SARVAM_API_KEY is set it is used for audio and video statements instead of OpenAI.
    sarvam_api_key: SecretStr = SecretStr("")
    sarvam_stt_model: str = "saaras:v4"
    sarvam_translate_model: str = "sarvam-translate:v1"  # supports all 22 scheduled languages; formal register
    sarvam_timeout_seconds: int = Field(default=120, ge=10, le=600)  # one request
    sarvam_batch_timeout_minutes: int = Field(default=90, ge=5, le=360)  # a long recording in the Batch API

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
    def _allowed_emails(self) -> list[str]:
        entries = [e.strip().lower().lstrip("@") for e in self.allowed_email_domains.split(",")]
        return [] if "*" in entries else [e for e in entries if e]

    @property
    def allowed_email_domain_list(self) -> list[str]:
        return [e for e in self._allowed_emails if "@" not in e]

    @property
    def signup_restricted(self) -> bool:
        return bool(self._allowed_emails)

    def may_sign_up(self, email: str) -> bool:
        allowed = self._allowed_emails
        return not allowed or email in allowed or email.rpartition("@")[2] in allowed

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    def production_problems(self) -> list[str]:
        """Settings that are unsafe or unusable once KATHAN is reachable from the internet."""
        if not self.is_production:
            return []
        problems = []
        secret = self.secret_key.get_secret_value()
        if len(secret) < 32 or secret.startswith("replace-with"):
            problems.append("SECRET_KEY must be a long random string (create one with: openssl rand -hex 32).")
        password = self.postgres_password.get_secret_value()
        if len(password) < 12 or password.startswith("replace-with"):
            problems.append("POSTGRES_PASSWORD must be a strong password (at least 12 characters).")
        if not self.email_configured:
            problems.append("SMTP_HOST, SMTP_USERNAME and SMTP_PASSWORD are needed, or nobody can receive a sign-in code.")
        if not self.allowed_email_domains.strip():
            problems.append("ALLOWED_EMAIL_DOMAINS must say who may create an account (or * to allow anyone).")
        return problems

    @property
    def email_sender(self) -> str:
        return self.smtp_from_email or self.smtp_username

    @property
    def sarvam_configured(self) -> bool:
        return bool(self.sarvam_api_key.get_secret_value().strip())

    @property
    def openai_stt_configured(self) -> bool:
        return self.stt_provider == "openai" and bool(self.openai_api_key.get_secret_value())

    @property
    def stt_configured(self) -> bool:
        return self.sarvam_configured or self.openai_stt_configured

    @property
    def stt_active_provider(self) -> str:
        """Who transcribes recordings: Sarvam when its key is set, else OpenAI when configured, else nobody."""
        return "sarvam" if self.sarvam_configured else "openai" if self.openai_stt_configured else "none"


@lru_cache
def get_settings() -> Settings:
    """Return the settings, read once and reused."""
    return Settings()
