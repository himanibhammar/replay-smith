"""Pytest configuration and shared test fixtures for DemoShop."""

import os
from decimal import Decimal
from typing import AsyncGenerator, Callable, Dict
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

# Force testing configuration in environment
os.environ["ENVIRONMENT"] = "testing"
os.environ["DEBUG"] = "true"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["BUG_MODE"] = "false"

from demo_shop.config import DemoShopSettings, get_settings
from demo_shop.database import Base, reset_engine
import demo_shop.database as db_module
from demo_shop.main import create_app
from demo_shop.seed import seed_database


@pytest.fixture(scope="session")
def base_test_settings() -> DemoShopSettings:
    """Provide base settings configured for testing with bug_mode=False."""
    get_settings.cache_clear()
    return DemoShopSettings(
        app_name="DemoShop Test API",
        environment="testing",
        debug=True,
        database_url="sqlite+aiosqlite:///:memory:",
        bug_mode=False,
    )


@pytest_asyncio.fixture
async def test_engine(base_test_settings: DemoShopSettings) -> AsyncGenerator[AsyncEngine, None]:
    """Provide an isolated, freshly-seeded in-memory SQLite AsyncEngine per test function."""
    reset_engine()
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Seed deterministic test data
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    async with session_factory() as session:
        await seed_database(session)

    # Bind globally for route dependency injection
    db_module._engine = engine
    db_module._session_factory = session_factory

    yield engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()
    reset_engine()


@pytest_asyncio.fixture
async def test_session(test_engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    """Provide an active database AsyncSession bound to the test engine."""
    factory = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    async with factory() as session:
        yield session


@pytest_asyncio.fixture
async def async_client(test_engine: AsyncEngine, base_test_settings: DemoShopSettings) -> AsyncGenerator[AsyncClient, None]:
    """Provide an AsyncClient for sending HTTP requests to the DemoShop ASGI application."""
    get_settings.cache_clear()
    app = create_app(settings=base_test_settings)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


@pytest_asyncio.fixture
async def user_auth_headers(async_client: AsyncClient) -> Dict[str, str]:
    """Fixture returning Authorization headers for seeded customer Alice."""
    resp = await async_client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "AlicePassword123!"},
    )
    assert resp.status_code == 200, f"Alice login failed: {resp.text}"
    token = resp.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def admin_auth_headers(async_client: AsyncClient) -> Dict[str, str]:
    """Fixture returning Authorization headers for seeded administrator."""
    resp = await async_client.post(
        "/api/v1/auth/login",
        json={"email": "admin@demoshop.internal", "password": "AdminPassword123!"},
    )
    assert resp.status_code == 200, f"Admin login failed: {resp.text}"
    token = resp.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}
