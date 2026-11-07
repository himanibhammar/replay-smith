"""Docker container target environment adapter for DemoShop and isolated containers."""

import asyncio
import logging
import shutil
import subprocess
from typing import Any, Dict, Optional
import httpx

from replaysmith.engine.replay.environment.target_environment import TargetEnvironment

logger = logging.getLogger("replaysmith.replay.docker_adapter")


class DockerEnvironmentAdapter(TargetEnvironment):
    """Manages isolated Docker container lifecycle for DemoShop benchmark execution."""

    def __init__(
        self,
        image_name: str = "replaysmith/demo-shop:latest",
        host_port: int = 8001,
        container_port: int = 8000,
        network_name: str = "replaysmith_sandbox_net",
        container_name_prefix: str = "replaysmith_demoshop",
    ) -> None:
        self.image_name = image_name
        self.host_port = host_port
        self.container_port = container_port
        self.network_name = network_name
        self.container_name = f"{container_name_prefix}_{host_port}"
        self.base_url = f"http://127.0.0.1:{host_port}"
        self._is_running = False
        self._bug_mode = False

    @classmethod
    def is_docker_available(cls) -> bool:
        """Verify whether docker CLI is installed and the daemon is reachable."""
        if not shutil.which("docker"):
            return False
        try:
            res = subprocess.run(
                ["docker", "info"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return res.returncode == 0
        except Exception:
            return False

    async def prepare(self) -> None:
        """Ensure isolated network exists without modifying existing networks."""
        if not self.is_docker_available():
            raise RuntimeError("Docker daemon is not accessible.")

        # Create isolated bridge network if missing
        proc = await asyncio.create_subprocess_exec(
            "docker", "network", "create", self.network_name,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()

    async def start(self, bug_mode: bool = False) -> str:
        """Launch isolated DemoShop container with configured BUG_MODE."""
        self._bug_mode = bug_mode

        # Stop any existing container with the exact target name first
        await self.cleanup()

        cmd = [
            "docker", "run", "-d",
            "--name", self.container_name,
            "--network", self.network_name,
            "-p", f"{self.host_port}:{self.container_port}",
            "-e", f"BUG_MODE={'true' if bug_mode else 'false'}",
            "-e", "ENVIRONMENT=testing",
            "-e", "DATABASE_URL=sqlite+aiosqlite:///./demoshop.db",
            self.image_name,
        ]

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()

        if proc.returncode != 0:
            err_msg = stderr.decode().strip()
            raise RuntimeError(f"Failed to start Docker container '{self.container_name}': {err_msg}")

        self._is_running = True
        logger.info("Launched Docker container '%s' on %s", self.container_name, self.base_url)
        ready = await self.wait_ready(timeout_seconds=20.0)
        if not ready:
            raise RuntimeError(f"Container '{self.container_name}' failed readiness check after launch.")
        return self.base_url

    async def wait_ready(self, timeout_seconds: float = 30.0) -> bool:
        """Poll health check endpoint until container is ready."""
        health_url = f"{self.base_url}/health"
        deadline = asyncio.get_event_loop().time() + timeout_seconds

        async with httpx.AsyncClient(timeout=2.0) as client:
            while asyncio.get_event_loop().time() < deadline:
                try:
                    resp = await client.get(health_url)
                    if resp.status_code == 200:
                        logger.info("Target container '%s' is ready", self.container_name)
                        return True
                except Exception:
                    pass
                await asyncio.sleep(0.5)

        logger.error("Target container '%s' failed readiness check within %ss", self.container_name, timeout_seconds)
        return False

    def get_base_url(self) -> str:
        return self.base_url

    async def reset_state(self, seed_id: Optional[str] = None) -> bool:
        """Trigger database reset and seeding inside target container."""
        # 1. Login as admin to get token
        login_url = f"{self.base_url}/api/v1/auth/login"
        reset_url = f"{self.base_url}/api/v1/admin/reset"

        async with httpx.AsyncClient(timeout=10.0) as client:
            try:
                login_resp = await client.post(
                    login_url,
                    json={"email": "admin@demoshop.internal", "password": "AdminPassword123!"},
                )
                if login_resp.status_code != 200:
                    logger.error("Admin login failed during Docker reset: %s", login_resp.text)
                    return False

                token = login_resp.json()["data"]["access_token"]
                reset_resp = await client.post(
                    reset_url,
                    headers={"Authorization": f"Bearer {token}"},
                )
                return reset_resp.status_code == 200
            except Exception as exc:
                logger.error("Error executing Docker reset state: %s", exc)
                return False

    def get_metadata(self) -> Dict[str, Any]:
        return {
            "type": "docker",
            "image": self.image_name,
            "container_name": self.container_name,
            "host_port": self.host_port,
            "network": self.network_name,
            "bug_mode": self._bug_mode,
            "base_url": self.base_url,
        }

    async def stop(self) -> None:
        """Stop container safely without pruning unrelated containers."""
        if self._is_running:
            proc = await asyncio.create_subprocess_exec(
                "docker", "stop", self.container_name,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await proc.communicate()
            self._is_running = False

    async def cleanup(self) -> None:
        """Remove container without touching unrelated containers."""
        proc = await asyncio.create_subprocess_exec(
            "docker", "rm", "-f", self.container_name,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()
        self._is_running = False
