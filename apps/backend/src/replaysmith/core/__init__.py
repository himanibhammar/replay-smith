"""ReplaySmith Core module: configuration, logging, and error handling."""

from replaysmith.core.config import Settings, get_settings
from replaysmith.core.exceptions import (
    ConfigurationError,
    DatabaseConnectionError,
    EntityConflictError,
    EntityNotFoundError,
    ReplaySmithException,
    ValidationException,
    register_exception_handlers,
)
from replaysmith.core.logging import (
    CorrelationIdMiddleware,
    get_correlation_id,
    mask_sensitive_data,
    set_correlation_id,
    setup_logging,
)

__all__ = [
    "Settings",
    "get_settings",
    "ReplaySmithException",
    "EntityNotFoundError",
    "EntityConflictError",
    "ConfigurationError",
    "DatabaseConnectionError",
    "ValidationException",
    "register_exception_handlers",
    "setup_logging",
    "get_correlation_id",
    "set_correlation_id",
    "mask_sensitive_data",
    "CorrelationIdMiddleware",
]
