"""Centralized structured logging with request correlation and secret masking."""

import logging
import re
import sys
import uuid
from contextvars import ContextVar
from typing import Optional
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

# Context variable to propagate correlation IDs across async task chains
correlation_id_ctx: ContextVar[Optional[str]] = ContextVar("correlation_id", default=None)

# Patterns for masking sensitive data in log outputs
_BEARER_PATTERN = re.compile(r"Bearer\s+([a-zA-Z0-9_\-\.]{8,})", re.IGNORECASE)
_PASSWORD_PATTERN = re.compile(
    r'(password|secret|token|api_key|private_key)["\']?\s*[:=]\s*["\']?([^"\'\s&]+)',
    re.IGNORECASE,
)
_CREDENTIAL_URL_PATTERN = re.compile(r"://([^:]+):([^@]+)@", re.IGNORECASE)


def get_correlation_id() -> Optional[str]:
    """Retrieve the current async context's correlation ID."""
    return correlation_id_ctx.get()


def set_correlation_id(correlation_id: str) -> None:
    """Set the correlation ID for the active async context."""
    correlation_id_ctx.set(correlation_id)


def mask_sensitive_data(text: str) -> str:
    """Mask known sensitive patterns (bearer tokens, passwords, database credentials)."""
    text = _BEARER_PATTERN.sub(r"Bearer ********", text)
    text = _PASSWORD_PATTERN.sub(r'\1="********"', text)
    text = _CREDENTIAL_URL_PATTERN.sub(r"://\1:********@", text)
    return text


class CorrelationIdFilter(logging.Filter):
    """Logging filter that injects the active correlation ID into log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        cid = get_correlation_id()
        record.correlation_id = cid if cid else "-"
        return True


class SecretMaskingFormatter(logging.Formatter):
    """Formatter that strips credentials and tokens before emitting to streams."""

    def format(self, record: logging.LogRecord) -> str:
        original = super().format(record)
        return mask_sensitive_data(original)


def setup_logging(level: Optional[str] = None) -> None:
    """Configure centralized logging format, filters, and severity thresholds."""
    log_level = (level or "INFO").upper()

    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(CorrelationIdFilter())
    handler.setFormatter(
        SecretMaskingFormatter(
            fmt="%(asctime)s [%(levelname)s] [%(correlation_id)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )

    # Configure root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, log_level, logging.INFO))
    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    # Configure framework-specific logger levels to prevent log flooding
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    """FastAPI/Starlette middleware that captures or mints request correlation IDs."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming_cid = request.headers.get("X-Correlation-ID") or request.headers.get("X-Request-ID")
        correlation_id = incoming_cid or f"req_{uuid.uuid4().hex[:16]}"
        set_correlation_id(correlation_id)

        response = await call_next(request)
        response.headers["X-Correlation-ID"] = correlation_id
        return response
