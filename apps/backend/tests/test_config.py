"""Unit tests for centralized configuration and settings validation."""

import pytest
from pydantic import ValidationError
from replaysmith.core.config import Settings


def test_default_settings() -> None:
    """Test that Settings loads safe defaults."""
    settings = Settings(
        environment="development",
        database_url="postgresql+asyncpg://replaysmith:pass@localhost:5432/db",
        backend_port=8000,
        cors_origins=["http://localhost:3000"],
    )
    assert settings.app_name == "ReplaySmith API"
    assert settings.backend_port == 8000
    assert settings.is_development is True
    assert settings.is_testing is False
    assert settings.is_production is False
    assert settings.is_sqlite is False
    assert "http://localhost:3000" in settings.cors_origins


def test_testing_environment() -> None:
    """Test environment helper properties under test configuration."""
    settings = Settings(
        environment="testing",
        database_url="sqlite+aiosqlite:///:memory:",
    )
    assert settings.is_testing is True
    assert settings.is_development is False
    assert settings.is_production is False
    assert settings.is_sqlite is True


def test_invalid_port_validation() -> None:
    """Test that invalid ports raise validation errors."""
    with pytest.raises(ValidationError) as exc_info:
        Settings(backend_port=70000)
    assert "Port must be between 1 and 65535" in str(exc_info.value)

    with pytest.raises(ValidationError):
        Settings(backend_port=0)


def test_cors_origins_parsing() -> None:
    """Test parsing CORS origins from comma-separated strings and JSON arrays."""
    # Comma-separated string
    s1 = Settings(cors_origins="https://app.example.com, https://api.example.com")
    assert s1.cors_origins == ["https://app.example.com", "https://api.example.com"]

    # JSON-encoded array string
    s2 = Settings(cors_origins='["https://demo.replaysmith.org", "http://localhost:3000"]')
    assert s2.cors_origins == ["https://demo.replaysmith.org", "http://localhost:3000"]

    # Direct Python list
    s3 = Settings(cors_origins=["http://localhost:3000"])
    assert s3.cors_origins == ["http://localhost:3000"]


def test_secret_str_redaction() -> None:
    """Test that SecretStr fields do not expose plaintext in repr or string representation."""
    settings = Settings(
        secret_key="my-super-secret-key-12345",
        redaction_mask_salt="salt-98765",
    )
    assert "my-super-secret-key-12345" not in repr(settings)
    assert "salt-98765" not in repr(settings)
    assert settings.secret_key.get_secret_value() == "my-super-secret-key-12345"
