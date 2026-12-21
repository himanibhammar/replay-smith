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

# Per-session basetemp. A single shared --basetemp (previously set in pyproject addopts) is wiped by EVERY new pytest
# session at startup, so a second session started while the first is running deleted the first session's tmp_path
# directories mid-test (reproduced: test_p27_upstream_timeout_* failed with FileNotFoundError on ledger.lock).
_TMP_ROOT = Path(os.environ.get("REPLAYSMITH_TEST_TMP", "d:/data/tmp_pytest"))


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    import shutil
    import time
    if config.option.basetemp is None:
        config.option.basetemp = _TMP_ROOT / f"s{os.getpid()}"
    # prune stale session directories of other (finished) sessions, never a recent one
    try:
        for d in _TMP_ROOT.glob("s[0-9]*"):
            if d.is_dir() and time.time() - d.stat().st_mtime > 24 * 3600:
                shutil.rmtree(d, ignore_errors=True)
    except OSError:
        pass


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


@pytest.fixture(autouse=True)
def _robust_container_readiness(monkeypatch):
    """Docker container readiness: production waits at most 20 s after launch, which a loaded machine (several suites, Docker Desktop busy) can exceed
    even though the container is healthy a moment later. Tests poll with a longer, configurable ceiling (REPLAYSMITH_TEST_READY_CEILING_S, default 90 s);
    polling still returns the moment /health answers, so healthy runs are not slower, and every assertion is unchanged."""
    from replaysmith.engine.replay.environment import docker_adapter
    ceiling = float(os.environ.get("REPLAYSMITH_TEST_READY_CEILING_S", "90"))
    original = docker_adapter.DockerEnvironmentAdapter.wait_ready

    async def wait_ready(self, timeout_seconds: float = 30.0):
        return await original(self, timeout_seconds=max(timeout_seconds, ceiling))
    monkeypatch.setattr(docker_adapter.DockerEnvironmentAdapter, "wait_ready", wait_ready)

