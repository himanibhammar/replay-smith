"""Secure runtime secret resolution and credential injection abstractions."""

from abc import ABC, abstractmethod
import os
from typing import Dict, Optional


class SecretProvider(ABC):
    """Abstract provider interface for securely supplying execution credentials."""

    @abstractmethod
    def get_secret(self, key: str) -> Optional[str]:
        """Retrieve the secret string associated with key, or None if unavailable."""
        pass

    @abstractmethod
    def has_secret(self, key: str) -> bool:
        """Check whether secret key exists."""
        pass


class InMemorySecretProvider(SecretProvider):
    """Execution-scoped in-memory secret provider with string masking defense."""

    def __init__(self, secrets: Optional[Dict[str, str]] = None) -> None:
        self._secrets: Dict[str, str] = {}
        if secrets:
            for k, v in secrets.items():
                if k and v is not None:
                    # Index with canonical lowercase and underscore representation
                    clean_k = k.strip().lower().replace("-", "_")
                    self._secrets[clean_k] = str(v)

    def set_secret(self, key: str, value: str) -> None:
        """Store or update a secret value."""
        clean_k = key.strip().lower().replace("-", "_")
        self._secrets[clean_k] = str(value)

    def get_secret(self, key: str) -> Optional[str]:
        """Retrieve secret by normalized key."""
        clean_k = key.strip().lower().replace("-", "_")
        return self._secrets.get(clean_k)

    def has_secret(self, key: str) -> bool:
        """Check if secret exists."""
        clean_k = key.strip().lower().replace("-", "_")
        return clean_k in self._secrets

    def __repr__(self) -> str:
        # Never disclose secret counts or values in string representation
        return f"<InMemorySecretProvider: {len(self._secrets)} secret key(s) configured>"

    def __str__(self) -> str:
        return "<InMemorySecretProvider: [REDACTED]>"


class EnvironmentSecretProvider(SecretProvider):
    """Retrieves execution secrets from environment variables."""

    def __init__(self, prefix: str = "REPLAY_SECRET_") -> None:
        self.prefix = prefix

    def get_secret(self, key: str) -> Optional[str]:
        clean_k = key.strip().upper().replace("-", "_")
        full_key = f"{self.prefix}{clean_k}"
        return os.environ.get(full_key) or os.environ.get(clean_k)

    def has_secret(self, key: str) -> bool:
        return self.get_secret(key) is not None

    def __repr__(self) -> str:
        return f"<EnvironmentSecretProvider prefix='{self.prefix}'>"

    def __str__(self) -> str:
        return "<EnvironmentSecretProvider: [REDACTED]>"
