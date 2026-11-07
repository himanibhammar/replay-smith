"""Generates pytest fixtures for clean state reset, environment configuration, and HTTP clients."""

from typing import List


class FixtureGenerator:
    """Generates standard pytest fixtures for standalone execution."""

    def generate_fixtures_block(
        self,
        default_target_origin: str = "http://localhost:8001",
        default_reset_endpoint: str = "/api/v1/admin/reset",
        default_auth_endpoint: str = "/api/v1/auth/login",
    ) -> str:
        """Generate standalone pytest fixtures for database reset and async HTTP client.

        Args:
            default_target_origin: Base URL of target application.
            default_reset_endpoint: Target database reset endpoint path.
            default_auth_endpoint: Target authentication endpoint path for admin reset.

        Returns:
            Python source string containing standard fixtures.
        """
        return f'''
TARGET_BASE_URL = os.environ.get("TARGET_BASE_URL", "{default_target_origin}").rstrip("/")
TARGET_RESET_ENDPOINT = os.environ.get("TARGET_RESET_ENDPOINT", "{default_reset_endpoint}")
TARGET_AUTH_ENDPOINT = os.environ.get("TARGET_AUTH_ENDPOINT", "{default_auth_endpoint}")
TARGET_ADMIN_EMAIL = os.environ.get("TARGET_ADMIN_EMAIL", os.environ.get("DEMOSHOP_ADMIN_EMAIL", "admin@demoshop.internal"))
TARGET_ADMIN_PASSWORD = os.environ.get("TARGET_ADMIN_PASSWORD", os.environ.get("DEMOSHOP_ADMIN_PASSWORD"))


@pytest.fixture(autouse=True)
def reset_target_state():
    """Ensure a clean database state before each regression test execution."""
    async def _do_reset():
        reset_ok = False
        if TARGET_ADMIN_PASSWORD:
            async with httpx.AsyncClient(base_url=TARGET_BASE_URL, timeout=10.0) as client:
                try:
                    admin_resp = await client.post(
                        TARGET_AUTH_ENDPOINT,
                        json={{"email": TARGET_ADMIN_EMAIL, "password": TARGET_ADMIN_PASSWORD}},
                    )
                    if admin_resp.status_code == 200:
                        resp_json = admin_resp.json()
                        data_obj = resp_json.get("data", resp_json) if isinstance(resp_json, dict) else {{}}
                        token = data_obj.get("access_token")
                        if token:
                            reset_resp = await client.post(
                                TARGET_RESET_ENDPOINT,
                                headers={{"Authorization": f"Bearer {{token}}"}},
                            )
                            if reset_resp.status_code == 200:
                                reset_ok = True
                except Exception:
                    pass

        if not reset_ok:
            # In-process fallback if target reset hook is available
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
