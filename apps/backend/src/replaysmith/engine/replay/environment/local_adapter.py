"""Local and in-process execution environment adapters for DemoShop."""

import asyncio
import logging
import os
import sys
from typing import Any, Dict, Optional
import httpx
from httpx import ASGITransport

from replaysmith.engine.replay.environment.target_environment import TargetEnvironment

logger = logging.getLogger("replaysmith.replay.local_adapter")


class InProcessEnvironmentAdapter(TargetEnvironment):
    """
    In-process ASGI environment adapter directly binding DemoShop FastAPI app.
    
    Provides high-speed, zero-dependency deterministic replay without external network ports.
    """

    def __init__(self, base_url: str = "http://localhost:8001") -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.app = None
        self.transport: Optional[ASGITransport] = None
        self._bug_mode = False

    async def prepare(self) -> None:
        pass

    async def start(self, bug_mode: bool = False) -> str:
        # Ensure demo-shop/src is discoverable on sys.path
        possible_paths = [
            os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../../../../../demo-shop/src")),
            os.path.abspath("demo-shop/src"),
            os.path.abspath("../demo-shop/src"),
            os.path.abspath("../../demo-shop/src"),
        ]
        for p in possible_paths:
            if os.path.isdir(p) and p not in sys.path:
                sys.path.insert(0, p)

        from demo_shop.config import get_settings
        from demo_shop.database import dispose_db, reset_engine
        from demo_shop.main import create_app

        os.environ["DEMO_SHOP_DATABASE_URL"] = "sqlite+aiosqlite:///./demoshop_replay.db"
        os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./demoshop_replay.db"
        os.environ["BUG_MODE"] = "true" if bug_mode else "false"

        self._bug_mode = bug_mode
        get_settings.cache_clear()
        await dispose_db()
        reset_engine()

        settings = get_settings()
        self.app = create_app(settings=settings)
        self.transport = ASGITransport(app=self.app)

        # Initialize clean database
        await self.reset_state()
        return self.base_url

    async def wait_ready(self, timeout_seconds: float = 10.0) -> bool:
        if not self.transport:
            return False
        async with httpx.AsyncClient(transport=self.transport, base_url=self.base_url) as client:
            try:
                resp = await client.get("/health")
                return resp.status_code == 200
            except Exception:
                return False

    def get_base_url(self) -> str:
        return self.base_url

    def get_transport(self) -> Optional[ASGITransport]:
        """Return the active ASGI transport for client binding."""
        return self.transport

    async def reset_state(self, seed_id: Optional[str] = None) -> bool:
        """Reset and seed the in-process SQLite database."""
        try:
            from demo_shop.seed import reset_and_seed_database
            await reset_and_seed_database()
            return True
        except Exception as exc:
            logger.error("In-process database reset failed: %s", exc)
            return False

    def get_metadata(self) -> Dict[str, Any]:
        return {
            "type": "in_process_asgi",
            "app": "demo_shop",
            "bug_mode": self._bug_mode,
            "base_url": self.base_url,
        }

    async def stop(self) -> None:
        self.transport = None
        self.app = None
        try:
            from demo_shop.database import dispose_db, reset_engine
            await dispose_db()
            reset_engine()
        except Exception:
            pass

    async def cleanup(self) -> None:
        await self.stop()
        # Clean up temporary database file if present
        for f in ("demoshop_replay.db", "demoshop_replay.db-shm", "demoshop_replay.db-wal"):
            if os.path.exists(f):
                try:
                    os.remove(f)
                except OSError:
                    pass


class LocalProcessEnvironmentAdapter(TargetEnvironment):
    """Subprocess environment adapter launching DemoShop via uvicorn."""

    def __init__(self, port: int = 8001, host: str = "127.0.0.1") -> None:
        self.port = port
        self.host = host
        self.base_url = f"http://{host}:{port}"
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._bug_mode = False

    async def prepare(self) -> None:
        pass

    async def start(self, bug_mode: bool = False) -> str:
        self._bug_mode = bug_mode
        await self.cleanup()

        env = os.environ.copy()
        env["BUG_MODE"] = "true" if bug_mode else "false"
        env["ENVIRONMENT"] = "testing"
        env["DATABASE_URL"] = "sqlite+aiosqlite:///./demoshop_proc.db"
        env["PYTHONPATH"] = "demo-shop/src"

        cmd = [
            sys.executable, "-m", "uvicorn",
            "demo_shop.main:app",
            "--host", self.host,
            "--port", str(self.port),
            "--log-level", "warning",
        ]

        self._proc = await asyncio.create_subprocess_exec(
            *cmd,
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        return self.base_url

    async def wait_ready(self, timeout_seconds: float = 15.0) -> bool:
        health_url = f"{self.base_url}/health"
        deadline = asyncio.get_event_loop().time() + timeout_seconds

        async with httpx.AsyncClient(timeout=1.5) as client:
            while asyncio.get_event_loop().time() < deadline:
                if self._proc and self._proc.returncode is not None:
                    return False
                try:
                    resp = await client.get(health_url)
                    if resp.status_code == 200:
                        return True
                except Exception:
                    pass
                await asyncio.sleep(0.4)

        return False

    def get_base_url(self) -> str:
        return self.base_url

    async def reset_state(self, seed_id: Optional[str] = None) -> bool:
        login_url = f"{self.base_url}/api/v1/auth/login"
        reset_url = f"{self.base_url}/api/v1/admin/reset"

        async with httpx.AsyncClient(timeout=5.0) as client:
            try:
                login_resp = await client.post(
                    login_url,
                    json={"email": "admin@demoshop.internal", "password": "AdminPassword123!"},
                )
                if login_resp.status_code != 200:
                    return False
                token = login_resp.json()["data"]["access_token"]
                reset_resp = await client.post(
                    reset_url,
                    headers={"Authorization": f"Bearer {token}"},
                )
                return reset_resp.status_code == 200
            except Exception:
                return False

    def get_metadata(self) -> Dict[str, Any]:
        return {
            "type": "local_process",
            "pid": self._proc.pid if self._proc else None,
            "port": self.port,
            "host": self.host,
            "bug_mode": self._bug_mode,
            "base_url": self.base_url,
        }

    async def stop(self) -> None:
        if self._proc and self._proc.returncode is None:
            self._proc.terminate()
            try:
                await asyncio.wait_for(self._proc.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                self._proc.kill()
        self._proc = None

    async def cleanup(self) -> None:
        await self.stop()
