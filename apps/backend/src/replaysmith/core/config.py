"""Centralized application configuration using Pydantic Settings."""

from functools import lru_cache
from typing import Any, List, Literal, Optional, Union
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """ReplaySmith centralized application settings.
    
    Reads from environment variables and local .env files, providing robust validation
    and secure defaults across environments.
    """

    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        populate_by_name=True,
        extra="ignore",
    )

    # Application Metadata
    app_name: str = Field(default="ReplaySmith API", alias="APP_NAME")
    app_version: str = Field(default="0.1.0", alias="APP_VERSION")
    environment: Literal["development", "testing", "production"] = Field(
        default="development", alias="ENVIRONMENT"
    )
    debug: bool = Field(default=False, alias="DEBUG")
    api_v1_prefix: str = Field(default="/api/v1", alias="API_V1_PREFIX")

    # Network / Server Configuration
    backend_host: str = Field(default="0.0.0.0", alias="BACKEND_HOST")
    backend_port: int = Field(default=8000, alias="BACKEND_PORT")
    allowed_hosts: Union[List[str], str] = Field(
        default=["localhost", "127.0.0.1"], alias="ALLOWED_HOSTS"
    )
    cors_origins: Union[List[str], str] = Field(
        default=["http://localhost:3000"], alias="CORS_ORIGINS"
    )

    # Database Configuration
    database_url: str = Field(
        default="postgresql+asyncpg://replaysmith:replaysmith_local_password@localhost:5432/replaysmith_dev",
        alias="DATABASE_URL",
    )
    db_pool_size: int = Field(default=10, alias="DB_POOL_SIZE")
    db_max_overflow: int = Field(default=20, alias="DB_MAX_OVERFLOW")
    db_pool_timeout: int = Field(default=30, alias="DB_POOL_TIMEOUT")
    db_echo: bool = Field(default=False, alias="DB_ECHO")

    # Redis Queue & Caching
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")

    # Logging & Observability
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO", alias="LOG_LEVEL"
    )

    # Execution & Limits
    worker_timeout_seconds: int = Field(default=600, alias="WORKER_TIMEOUT_SECONDS")
    max_har_upload_size_mb: int = Field(default=50, alias="MAX_HAR_UPLOAD_SIZE_MB")
    workflow_storage_dir: str = Field(default="./storage/workflows", alias="WORKFLOW_STORAGE_DIR")

    # Secrets & Cryptographic Tokens
    secret_key: SecretStr = Field(
        default=SecretStr("change-this-insecure-key-for-local-development-only"),
        alias="SECRET_KEY",
    )
    redaction_mask_salt: SecretStr = Field(
        default=SecretStr("local-dev-redaction-salt-do-not-use-in-prod"),
        alias="REDACTION_MASK_SALT",
    )

    # GitHub App Credentials (Optional in local / offline evaluation)
    github_app_id: Optional[str] = Field(default=None, alias="GITHUB_APP_ID")
    github_app_private_key_path: Optional[str] = Field(
        default=None, alias="GITHUB_APP_PRIVATE_KEY_PATH"
    )
    github_app_client_id: Optional[str] = Field(default=None, alias="GITHUB_APP_CLIENT_ID")
    github_app_client_secret: Optional[SecretStr] = Field(
        default=None, alias="GITHUB_APP_CLIENT_SECRET"
    )
    github_webhook_secret: Optional[SecretStr] = Field(
        default=None, alias="GITHUB_WEBHOOK_SECRET"
    )

    @field_validator("backend_port")
    @classmethod
    def validate_port(cls, v: int) -> int:
        if not (1 <= v <= 65535):
            raise ValueError(f"Port must be between 1 and 65535, received {v}")
        return v

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, v: Any) -> List[str]:
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("[") and v.endswith("]"):
                import json
                try:
                    parsed = json.loads(v)
                    if isinstance(parsed, list):
                        return [str(item).strip() for item in parsed if item]
                except json.JSONDecodeError:
                    pass
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        if isinstance(v, list):
            return [str(origin).strip() for origin in v if str(origin).strip()]
        return ["http://localhost:3000"]

    @field_validator("allowed_hosts", mode="before")
    @classmethod
    def parse_allowed_hosts(cls, v: Any) -> List[str]:
        if isinstance(v, str):
            return [host.strip() for host in v.split(",") if host.strip()]
        if isinstance(v, list):
            return [str(host).strip() for host in v if str(host).strip()]
        return ["localhost", "127.0.0.1"]

    @property
    def is_development(self) -> bool:
        return self.environment == "development"

    @property
    def is_testing(self) -> bool:
        return self.environment == "testing"

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache()
def get_settings() -> Settings:
    """Obtain cached singleton application settings instance."""
    return Settings()
