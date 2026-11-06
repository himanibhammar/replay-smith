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
def reset_target_state():
    """Ensure a clean database state before each regression test execution."""
    async def _do_reset():
        async with httpx.AsyncClient(base_url=TARGET_BASE_URL, timeout=10.0) as client:
            try:
                admin_resp = await client.post(
                    "/api/v1/auth/login",
                    json={{"email": "admin@demoshop.internal", "password": os.environ.get("DEMOSHOP_ADMIN_PASSWORD", "AdminPassword123!")}},
                )
                if admin_resp.status_code == 200:
                    resp_json = admin_resp.json()
                    data_obj = resp_json.get("data", resp_json) if isinstance(resp_json, dict) else {{}}
                    token = data_obj.get("access_token")
                    if token:
                        await client.post(
                            "/api/v1/admin/reset",
                            headers={{"Authorization": f"Bearer {{token}}"}},
                        )
            except Exception:
                pass
        # In-process fallback if available
        try:
            from demo_shop.seed import reset_and_seed_database
            await reset_and_seed_database()
        except Exception:
            pass

    asyncio.run(_do_reset())
    yield


@pytest.fixture
async def api_client():
    """Async HTTP client configured for isolated target execution."""
    async with httpx.AsyncClient(base_url=TARGET_BASE_URL, timeout=30.0) as client:
        yield client
'''
