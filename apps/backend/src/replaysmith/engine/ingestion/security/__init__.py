"""Sensitive data redaction and pseudonymization module."""

from replaysmith.engine.ingestion.security.redaction import SensitiveDataRedactor
from replaysmith.engine.ingestion.security.sensitive_fields import (
    DEFAULT_SENSITIVE_BODY_KEYS,
    DEFAULT_SENSITIVE_HEADERS,
    DEFAULT_SENSITIVE_QUERY_PARAMS,
)

__all__ = [
    "DEFAULT_SENSITIVE_BODY_KEYS",
    "DEFAULT_SENSITIVE_HEADERS",
    "DEFAULT_SENSITIVE_QUERY_PARAMS",
    "SensitiveDataRedactor",
]
