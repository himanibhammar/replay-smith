"""Pytest configuration and shared asynchronous test fixtures."""

import os
from pathlib import Path
import sys
from typing import AsyncGenerator

# Ensure demo-shop src is discoverable for integration benchmarks
_repo_root = Path(__file__).resolve().parent.parent.parent.parent
_demo_shop_src = _repo_root / "demo-shop" / "src"
if _demo_shop_src.exists() and str(_demo_shop_src) not in sys.path:
    sys.path.insert(0, str(_demo_shop_src))

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from replaysmith.core.config import Settings
from replaysmith.db.base import Base
from replaysmith.db.session import reset_engine
from replaysmith.main import create_app

# Force testing environment variables
os.environ["ENVIRONMENT"] = "testing"
os.environ["DEBUG"] = "true"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"


@pytest.fixture(scope="session")
def test_settings() -> Settings:
    """Fixture providing isolated Settings configured for testing."""
    return Settings(
        app_name="ReplaySmith Test API",
        environment="testing",
        debug=True,
        database_url="sqlite+aiosqlite:///:memory:",
        cors_origins=["http://testserver", "http://localhost:3000"],
    )


@pytest_asyncio.fixture
async def test_engine(test_settings: Settings) -> AsyncGenerator[AsyncEngine, None]:
    """Fixture providing an isolated in-memory SQLite AsyncEngine."""
    reset_engine()
    engine = create_async_engine(
        test_settings.database_url,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()
    reset_engine()


@pytest_asyncio.fixture
async def test_session(test_engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    """Fixture providing an active AsyncSession bound to the test engine."""
    factory = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with factory() as session:
        yield session
        await session.rollback()


@pytest_asyncio.fixture
async def async_client(test_engine: AsyncEngine, test_settings: Settings) -> AsyncGenerator[AsyncClient, None]:
    """Fixture providing an AsyncClient communicating directly with the ASGI application."""
    # Temporarily bind the test engine to db.session singleton
    import replaysmith.db.session as db_session
    db_session._engine = test_engine
    db_session._session_factory = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    app = create_app(settings=test_settings)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    reset_engine()
