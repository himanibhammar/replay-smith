"""Centralized exception hierarchy and standardized HTTP exception handlers."""

import logging
from typing import Any, Optional
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from replaysmith.core.logging import get_correlation_id

logger = logging.getLogger("replaysmith.exceptions")


class ReplaySmithException(Exception):
    """Base exception for all domain and operational errors in ReplaySmith."""

    def __init__(
        self,
        message: str = "An unexpected internal error occurred.",
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        error_code: str = "INTERNAL_ERROR",
        detail: Optional[Any] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code
        self.detail = detail


class EntityNotFoundError(ReplaySmithException):
    """Raised when a requested resource or entity does not exist."""

    def __init__(self, message: str = "Resource not found.", detail: Optional[Any] = None) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_404_NOT_FOUND,
            error_code="NOT_FOUND",
            detail=detail,
        )


class BadRequestError(ReplaySmithException):
    """Raised when client input is invalid, malformed, or violates size constraints."""

    def __init__(self, message: str = "Bad request.", detail: Optional[Any] = None) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="BAD_REQUEST",
            detail=detail,
        )


class EntityConflictError(ReplaySmithException):
    """Raised when an operation conflicts with existing entity state."""

    def __init__(self, message: str = "Resource conflict.", detail: Optional[Any] = None) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_409_CONFLICT,
            error_code="CONFLICT",
            detail=detail,
        )


class ConfigurationError(ReplaySmithException):
    """Raised when invalid or incomplete configuration prevents operation."""

    def __init__(self, message: str = "Configuration error.", detail: Optional[Any] = None) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            error_code="CONFIGURATION_ERROR",
            detail=detail,
        )


class DatabaseConnectionError(ReplaySmithException):
    """Raised when database connectivity cannot be established."""

    def __init__(self, message: str = "Database unavailable.", detail: Optional[Any] = None) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            error_code="DATABASE_UNAVAILABLE",
            detail=detail,
        )


class ValidationException(ReplaySmithException):
    """Raised when business or domain validation constraints fail."""

    def __init__(self, message: str = "Validation failed.", detail: Optional[Any] = None) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            error_code="VALIDATION_ERROR",
            detail=detail,
        )


def register_exception_handlers(app: FastAPI) -> None:
    """Register centralized exception handlers on the FastAPI application."""

    @app.exception_handler(ReplaySmithException)
    async def replaysmith_exception_handler(
        request: Request, exc: ReplaySmithException
    ) -> JSONResponse:
        cid = get_correlation_id()
        logger.warning(
            "ReplaySmithException [%s]: %s (path: %s)",
            exc.error_code,
            exc.message,
            request.url.path,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "status": "error",
                "error_code": exc.error_code,
                "message": exc.message,
                "detail": exc.detail,
                "correlation_id": cid,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        cid = get_correlation_id()
        logger.info(
            "Request validation failed on %s: %s",
            request.url.path,
            exc.errors(),
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "status": "error",
                "error_code": "VALIDATION_ERROR",
                "message": "Request validation failed.",
                "detail": exc.errors(),
                "correlation_id": cid,
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        cid = get_correlation_id()
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "status": "error",
                "error_code": f"HTTP_{exc.status_code}",
                "message": exc.detail or "HTTP error occurred.",
                "detail": None,
                "correlation_id": cid,
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        cid = get_correlation_id()
        logger.exception("Unhandled application error on %s: %s", request.url.path, exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "status": "error",
                "error_code": "INTERNAL_SERVER_ERROR",
                "message": "An internal server error occurred.",
                "detail": None,
                "correlation_id": cid,
            },
        )
