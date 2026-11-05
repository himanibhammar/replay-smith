"""SQLAlchemy 2.x asynchronous engine and session lifecycle management."""

import logging
from typing import AsyncGenerator, Optional
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool, StaticPool
from replaysmith.core.config import Settings, get_settings

logger = logging.getLogger("replaysmith.db")

_engine: Optional[AsyncEngine] = None
_session_factory: Optional[async_sessionmaker[AsyncSession]] = None


def get_async_engine(custom_url: Optional[str] = None, settings: Optional[Settings] = None) -> AsyncEngine:
    """Retrieve or initialize the centralized AsyncEngine singleton."""
    global _engine
    if _engine is not None and custom_url is None:
        return _engine

    cfg = settings or get_settings()
    url = custom_url or cfg.database_url

    engine_kwargs: dict = {
        "echo": cfg.db_echo,
        "future": True,
    }

    if url.startswith("sqlite"):
        engine_kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in url or "mode=memory" in url:
            engine_kwargs["poolclass"] = StaticPool
        else:
            engine_kwargs["poolclass"] = NullPool
    else:
        # PostgreSQL / Production async connection pool
        engine_kwargs.update({
            "pool_size": cfg.db_pool_size,
            "max_overflow": cfg.db_max_overflow,
            "pool_timeout": cfg.db_pool_timeout,
            "pool_pre_ping": True,
        })

    engine = create_async_engine(url, **engine_kwargs)
    if custom_url is None:
        _engine = engine
    return engine


def get_session_factory(
    engine: Optional[AsyncEngine] = None,
) -> async_sessionmaker[AsyncSession]:
    """Retrieve or initialize the async sessionmaker factory."""
    global _session_factory
    if _session_factory is not None and engine is None:
        return _session_factory

    active_engine = engine or get_async_engine()
    factory = async_sessionmaker(
        bind=active_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    if engine is None:
        _session_factory = factory
    return factory


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an isolated, transaction-managed AsyncSession."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception as exc:
            await session.rollback()
            logger.error("Transaction rolled back due to error: %s", exc)
            raise
        finally:
            await session.close()


async def dispose_engine() -> None:
    """Gracefully dispose and close the global database engine connection pool."""
    global _engine, _session_factory
    if _engine is not None:
        logger.info("Disposing database connection pool...")
        await _engine.dispose()
        _engine = None
        _session_factory = None
        logger.info("Database connection pool disposed.")


def reset_engine() -> None:
    """Reset engine and session factory references (primarily for testing)."""
    global _engine, _session_factory
    _engine = None
    _session_factory = None
