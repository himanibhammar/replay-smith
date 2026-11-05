"""Database connectivity health checking and latency diagnostics."""

import logging
import re
import time
from typing import Any, Dict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("replaysmith.db.health")

_PASSWORD_REGEX = re.compile(r"://([^:]+):([^@]+)@")


def sanitize_db_error(error_message: str) -> str:
    """Mask any database credentials that might leak in exception strings."""
    return _PASSWORD_REGEX.sub(r"://\1:********@", error_message)


async def check_database_health(session: AsyncSession) -> Dict[str, Any]:
    """Execute an active probe against the database and measure roundtrip latency.
    
    Returns a structured dictionary indicating connectivity status, latency,
    and engine dialect. Never leaks connection credentials on failure.
    """
    start_time = time.perf_counter()
    try:
        result = await session.execute(text("SELECT 1"))
        val = result.scalar()
        elapsed_ms = (time.perf_counter() - start_time) * 1000.0

        if val != 1:
            return {
                "status": "unhealthy",
                "error": "Unexpected query output: expected 1",
                "latency_ms": round(elapsed_ms, 2),
            }

        dialect_name = session.bind.dialect.name if session.bind else "unknown"
        return {
            "status": "healthy",
            "latency_ms": round(elapsed_ms, 2),
            "dialect": dialect_name,
        }
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - start_time) * 1000.0
        sanitized = sanitize_db_error(str(exc))
        logger.warning("Database connectivity check failed: %s", sanitized)
        return {
            "status": "unhealthy",
            "error": sanitized,
            "latency_ms": round(elapsed_ms, 2),
        }
