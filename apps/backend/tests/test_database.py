"""Integration tests for SQLAlchemy 2.x asynchronous database foundation."""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from replaysmith.db.base import Base, TimestampMixin
from replaysmith.db.health import check_database_health, sanitize_db_error
from replaysmith.db.session import dispose_engine, get_async_engine, get_session_factory, reset_engine


class DummyEntity(Base, TimestampMixin):
    """Dummy entity to test declarative base and table creation."""
    __tablename__ = "dummy_entity"
    from sqlalchemy.orm import Mapped, mapped_column
    from sqlalchemy import Integer, String

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50), nullable=False)


@pytest.mark.asyncio
async def test_sqlite_integration(test_engine: AsyncEngine, test_session: AsyncSession) -> None:
    """Validate genuine SQLite in-memory execution and dialect identification."""
    result = await test_session.execute(text("SELECT 1 AS probe"))
    val = result.scalar()
    assert val == 1
    assert test_session.bind.dialect.name == "sqlite"


@pytest.mark.asyncio
async def test_entity_creation_and_timestamp(test_engine: AsyncEngine, test_session: AsyncSession) -> None:
    """Validate declarative model creation and automatic timestamp generation."""
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    entity = DummyEntity(name="replaysmith_test")
    test_session.add(entity)
    await test_session.flush()

    assert entity.id is not None
    assert entity.name == "replaysmith_test"
    assert entity.created_at is not None
    assert entity.updated_at is not None
    assert "replaysmith_test" in repr(entity)


@pytest.mark.asyncio
async def test_database_health_check_healthy(test_session: AsyncSession) -> None:
    """Test that check_database_health returns healthy on active connection."""
    health = await check_database_health(test_session)
    assert health["status"] == "healthy"
    assert health["dialect"] == "sqlite"
    assert "latency_ms" in health
    assert isinstance(health["latency_ms"], float)


@pytest.mark.asyncio
async def test_database_health_check_failure() -> None:
    """Test check_database_health when session execution raises an error."""
    engine = create_async_engine("sqlite+aiosqlite:///invalid_path_segment/nonexistent/db.sqlite")
    factory = async_sessionmaker(bind=engine, class_=AsyncSession)
    async with factory() as session:
        health = await check_database_health(session)
    assert health["status"] == "unhealthy"
    assert "error" in health
    await engine.dispose()


def test_sanitize_db_error() -> None:
    """Verify that credentials in connection exception strings are masked."""
    leaked = "Connection failed to postgresql://admin:SuperSecret123@db.prod.internal:5432/app"
    sanitized = sanitize_db_error(leaked)
    assert "SuperSecret123" not in sanitized
    assert "postgresql://admin:********@db.prod.internal:5432/app" in sanitized


@pytest.mark.asyncio
async def test_engine_lifecycle() -> None:
    """Verify engine and session factory creation and clean disposal."""
    reset_engine()
    engine = get_async_engine("sqlite+aiosqlite:///:memory:")
    assert engine is not None
    factory = get_session_factory(engine)
    assert factory is not None
    async with factory() as session:
        res = await session.execute(text("SELECT 1"))
        assert res.scalar() == 1

    await dispose_engine()
    reset_engine()
