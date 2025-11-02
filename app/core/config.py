"""Application configuration with Pydantic Settings."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, RedisDsn, field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings."""

    # Application
    app_name: str = Field(default="PayDoc AI", description="Application name")
    app_version: str = Field(default="1.0.0", description="Application version")
    debug: bool = Field(default=False, description="Debug mode")
    environment: Literal["development", "testing", "staging", "production"] = Field(
        default="development", description="Environment"
    )

    # API
    api_v1_prefix: str = Field(default="/v1", description="API v1 prefix")
    allowed_hosts_str: str = Field(
        default="localhost,127.0.0.1,0.0.0.0", description="Allowed hosts (comma-separated)", alias="ALLOWED_HOSTS"
    )
    cors_origins_str: str = Field(
        default="http://localhost:3000,http://localhost:8080",
        description="CORS origins (comma-separated)",
        alias="CORS_ORIGINS"
    )

    @property
    def allowed_hosts(self) -> list[str]:
        """Get allowed hosts as list."""
        return [host.strip() for host in self.allowed_hosts_str.split(",") if host.strip()]

    @property
    def cors_origins(self) -> list[str]:
        """Get CORS origins as list."""
        return [origin.strip() for origin in self.cors_origins_str.split(",") if origin.strip()]

    # Database
    database_url: PostgresDsn = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/paydoc_ai",
        description="Database URL",
    )
    database_echo: bool = Field(default=False, description="Database echo SQL")

    # Redis
    redis_url: RedisDsn = Field(
        default="redis://localhost:6379/0", description="Redis URL"
    )

    # Celery
    celery_broker_url: str = Field(
        default="redis://localhost:6379/1", description="Celery broker URL"
    )
    celery_result_backend: str = Field(
        default="redis://localhost:6379/2", description="Celery result backend"
    )

    # File uploads
    upload_dir: str = Field(default="/app/uploads", description="Upload directory")
    max_file_size: int = Field(
        default=10 * 1024 * 1024, description="Max file size in bytes (10MB)"
    )
    allowed_file_types_str: str = Field(
        default="pdf,jpg,jpeg,png", description="Allowed file types (comma-separated)", alias="ALLOWED_FILE_TYPES"
    )

    # OCR
    ocr_languages_str: str = Field(
        default="ru,en", description="OCR languages (comma-separated)", alias="OCR_LANGUAGES"
    )
    ocr_cache_ttl: int = Field(
        default=3600, description="OCR cache TTL in seconds"
    )

    @property
    def allowed_file_types(self) -> list[str]:
        """Get allowed file types as list."""
        return [ft.strip() for ft in self.allowed_file_types_str.split(",") if ft.strip()]

    @property
    def ocr_languages(self) -> list[str]:
        """Get OCR languages as list."""
        return [lang.strip() for lang in self.ocr_languages_str.split(",") if lang.strip()]

    # External services
    accounting_api_url: str = Field(
        default="http://localhost:9000", description="Accounting API URL"
    )
    accounting_api_timeout: int = Field(
        default=10, description="Accounting API timeout in seconds"
    )
    accounting_api_retries: int = Field(
        default=3, description="Accounting API retries"
    )

    # Circuit breaker
    circuit_breaker_failure_threshold: int = Field(
        default=5, description="Circuit breaker failure threshold"
    )
    circuit_breaker_recovery_timeout: int = Field(
        default=60, description="Circuit breaker recovery timeout in seconds"
    )

    # Rate limiting
    rate_limit_requests: int = Field(
        default=10, description="Rate limit requests per minute"
    )
    rate_limit_window: int = Field(
        default=60, description="Rate limit window in seconds"
    )

    # Notifications
    slack_webhook_url: str | None = Field(
        default=None, description="Slack webhook URL"
    )
    notification_enabled: bool = Field(
        default=True, description="Enable notifications"
    )

    # Monitoring
    prometheus_enabled: bool = Field(default=True, description="Enable Prometheus")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO", description="Log level"
    )
    log_format: Literal["json", "text"] = Field(
        default="json", description="Log format"
    )

    # Security
    secret_key: str = Field(
        default="dev-secret-key-change-in-production",
        description="Secret key for JWT",
    )

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": False,
        "extra": "ignore",
    }

    @field_validator("database_url", mode="before")
    @classmethod
    def validate_database_url(cls, v: str) -> str:
        """Validate database URL."""
        if isinstance(v, str) and not v.startswith(("postgresql://", "postgresql+asyncpg://")):
            raise ValueError("Database URL must start with postgresql:// or postgresql+asyncpg://")
        return v

    @field_validator("redis_url", mode="before")
    @classmethod
    def validate_redis_url(cls, v: str) -> str:
        """Validate Redis URL."""
        if isinstance(v, str) and not v.startswith("redis://"):
            raise ValueError("Redis URL must start with redis://")
        return v


@lru_cache()
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


# Global settings instance
settings = get_settings()
