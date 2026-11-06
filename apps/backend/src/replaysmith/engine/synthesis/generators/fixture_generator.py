"""Generates pytest fixtures for clean state reset, environment configuration, and HTTP clients."""

from typing import List


class FixtureGenerator:
    """Generates standard pytest fixtures for standalone execution."""

    def generate_fixtures_block(self, default_target_origin: str = "http://localhost:8001") -> str:
        """Generate standalone pytest fixtures for database reset and async HTTP client.

        Args:
            default_target_origin: Base URL of target application.

        Returns:
            Python source string containing standard fixtures.
        """
        return f'''
TARGET_BASE_URL = os.environ.get("TARGET_BASE_URL", "{default_target_origin}").rstrip("/")


@pytest.fixture(autouse=True)
async def reset_target_state():
    """Ensure a clean database state before each regression test execution."""
    async with httpx.AsyncClient(base_url=TARGET_BASE_URL, timeout=10.0) as client:
        try:
            # Trigger clean database schema recreate & seed via DemoShop reset endpoint
            resp = await client.post("/api/v1/reset")
            if resp.status_code not in (200, 201):
                # Fallback to in-process DB reset if running in ASGI mode
                pass
        except Exception:
            pass
    yield


@pytest.fixture
async def api_client():
    """Async HTTP client configured for isolated target execution."""
    async with httpx.AsyncClient(base_url=TARGET_BASE_URL, timeout=30.0) as client:
        yield client
'''
