"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = BACKEND_DIR / ".env"


class Settings(BaseSettings):
    """Runtime settings for the ProofLedger backend.

    Core application settings can be overridden via environment variables
    prefixed with ``PROOFLEDGER_`` (for example, ``PROOFLEDGER_ENVIRONMENT``).
    Gemini settings are read from ``GEMINI_API_KEY`` and ``GEMINI_MODEL``
    (in the environment or ``backend/.env``). Secrets must never be hardcoded.
    """

    app_name: str = "ProofLedger API"
    app_version: str = "0.1.0"
    environment: str = "development"
    debug: bool = False
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"
    cors_origins: str = ""  # Comma-separated allowed origins (PROOFLEDGER_CORS_ORIGINS)
    database_url: str = ""  # PostgreSQL/SQLAlchemy URL (PROOFLEDGER_DATABASE_URL)
    firebase_project_id: str | None = None  # PROOFLEDGER_FIREBASE_PROJECT_ID
    gcs_bucket: str | None = None  # PROOFLEDGER_GCS_BUCKET
    signed_url_ttl_seconds: int = Field(default=300, ge=60, le=900)
    extraction_requests_per_minute: int = Field(default=5, ge=1, le=60)

    max_upload_size_bytes: int = 15 * 1024 * 1024  # 15 MB
    max_pages_per_pdf: int = Field(default=30, ge=1)
    max_documents_per_pdf: int = Field(default=20, ge=1)
    gemini_max_concurrency: int = Field(default=3, ge=1, le=10)
    gemini_retry_delay_seconds: float = Field(default=0.5, ge=0.0, le=10.0)
    gemini_timeout_ms: int = Field(default=90_000, ge=5_000, le=180_000)

    gemini_api_key: SecretStr | None = Field(
        default=None,
        validation_alias="GEMINI_API_KEY",
    )
    gemini_model: str | None = Field(
        default=None,
        validation_alias="GEMINI_MODEL",
    )

    model_config = SettingsConfigDict(
        env_prefix="PROOFLEDGER_",
        env_file=str(DEFAULT_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )


    def get_cors_origins(self) -> list[str]:
        """Return normalized list of explicitly configured CORS origins."""
        return [
            origin.strip().rstrip("/")
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]

    @property
    def persistence_enabled(self) -> bool:
        """Return whether the authenticated persistent workflow is configured."""
        return bool(self.database_url.strip())


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
