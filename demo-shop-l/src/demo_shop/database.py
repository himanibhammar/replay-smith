"""Asynchronous database engine, session factory, and declarative base for DemoShop."""

import logging
from typing import AsyncGenerator, Optional
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool, StaticPool
from demo_shop.config import DemoShopSettings, get_settings

logger = logging.getLogger("demo_shop.db")

_engine: Optional[AsyncEngine] = None
_session_factory: Optional[async_sessionmaker[AsyncSession]] = None


class Base(DeclarativeBase):
    """Declarative base class for all DemoShop entities."""
    pass


def get_engine(custom_url: Optional[str] = None, settings: Optional[DemoShopSettings] = None) -> AsyncEngine:
    """Initialize or return existing AsyncEngine instance."""
    global _engine
    if _engine is not None and custom_url is None:
        return _engine

    cfg = settings or get_settings()
    url = custom_url or cfg.database_url

    engine_kwargs: dict = {"echo": cfg.db_echo}
    if url.startswith("sqlite"):
        engine_kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in url or "mode=memory" in url:
            engine_kwargs["poolclass"] = StaticPool
        else:
            engine_kwargs["poolclass"] = NullPool
    else:
        engine_kwargs.update({
            "pool_size": 10,
            "max_overflow": 20,
            "pool_pre_ping": True,
        })

    engine = create_async_engine(url, **engine_kwargs)
    if custom_url is None:
        _engine = engine
    return engine


def get_session_factory(engine: Optional[AsyncEngine] = None) -> async_sessionmaker[AsyncSession]:
    """Retrieve or initialize the async sessionmaker factory."""
    global _session_factory
    if _session_factory is not None and engine is None:
        return _session_factory

    active_engine = engine or get_engine()
    factory = async_sessionmaker(
        bind=active_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    if engine is None:
        _session_factory = factory
    return factory


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an isolated AsyncSession with automatic transaction rollback on failure."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception as exc:
            await session.rollback()
            logger.error("Database transaction rolled back: %s", exc)
            raise
        finally:
            await session.close()


async def dispose_db() -> None:
    """Close and dispose database connection pool."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


def reset_engine() -> None:
    """Reset engine singleton for testing."""
    global _engine, _session_factory
    _engine = None
    _session_factory = None
