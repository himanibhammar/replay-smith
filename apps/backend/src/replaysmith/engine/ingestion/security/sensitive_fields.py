"""Default lists, patterns, and configuration for sensitive data detection."""

from typing import Set

# Canonical lowercased sensitive HTTP headers
DEFAULT_SENSITIVE_HEADERS: Set[str] = {
    "authorization",
    "proxy-authorization",
    "cookie",
    "set-cookie",
    "x-api-key",
    "x-auth-token",
    "api-key",
    "apikey",
    "x-csrf-token",
    "x-xsrf-token",
    "session",
    "x-session-id",
    "x-access-token",
}

# Sensitive query parameter keys
DEFAULT_SENSITIVE_QUERY_PARAMS: Set[str] = {
    "token",
    "access_token",
    "refresh_token",
    "api_key",
    "apikey",
    "key",
    "secret",
    "auth",
    "password",
    "pwd",
    "signature",
    "sig",
    "session",
    "session_id",
}

# Sensitive keys in JSON objects and form URL-encoded bodies
DEFAULT_SENSITIVE_BODY_KEYS: Set[str] = {
    "password",
    "pass",
    "pwd",
    "new_password",
    "old_password",
    "confirm_password",
    "token",
    "access_token",
    "refresh_token",
    "id_token",
    "auth_token",
    "client_secret",
    "secret",
    "secret_key",
    "api_key",
    "apikey",
    "private_key",
    "credit_card",
    "card_number",
    "pan",
    "cvv",
    "cvc",
    "security_code",
    "ssn",
    "social_security",
    "pin",
}
