"""Centralized configuration for the reference e-commerce application."""

from decimal import Decimal
from functools import lru_cache
from typing import Literal
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class DemoShopSettings(BaseSettings):
    """Configuration settings for DemoShop reference benchmark application."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        populate_by_name=True,
        extra="ignore",
    )

    app_name: str = Field(default="DemoShop Reference API", alias="APP_NAME")
    app_version: str = Field(default="0.1.0", alias="APP_VERSION")
    environment: Literal["development", "testing", "production"] = Field(
        default="development", alias="ENVIRONMENT"
    )
    debug: bool = Field(default=False, alias="DEBUG")
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8000, alias="PORT")

    # Database
    database_url: str = Field(
        default="sqlite+aiosqlite:///./demo_shop.db", alias="DATABASE_URL"
    )
    db_echo: bool = Field(default=False, alias="DB_ECHO")

    # Security & JWT
    jwt_secret: SecretStr = Field(
        default=SecretStr("demoshop-insecure-secret-key-for-local-testing-only-12345"),
        alias="JWT_SECRET",
    )
    jwt_algorithm: str = Field(default="HS256", alias="JWT_ALGORITHM")
    jwt_expiration_minutes: int = Field(default=1440, alias="JWT_EXPIRATION_MINUTES")

    # E-commerce Business Rules
    tax_rate: Decimal = Field(default=Decimal("0.05"), alias="TAX_RATE")  # 5% tax

    # Bug Injection Controller
    # When BUG_MODE=True, enables the controlled defect in coupon calculation (BUG-001)
    bug_mode: bool = Field(default=False, alias="BUG_MODE")

    @property
    def is_buggy(self) -> bool:
        """Indicates whether intentional defect benchmark mode is active."""
        return self.bug_mode


@lru_cache()
def get_settings() -> DemoShopSettings:
    """Retrieve cached application settings instance."""
    return DemoShopSettings()
