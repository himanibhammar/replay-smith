"""Restricted Docker-based execution sandbox for untrusted candidate repair code."""

import asyncio
import logging
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time
from typing import Any, Dict, List, Optional
import httpx
from pydantic import BaseModel, Field

logger = logging.getLogger("replaysmith.repair.sandbox")


class DockerSandboxConfig(BaseModel):
    """Resource bounds and security constraints for candidate execution container."""
    image_name: str = Field(default="replaysmith/demo-shop:latest", description="Base container image.")
    cpu_limit: str = Field(default="2.0", description="CPU quota limit.")
    memory_limit: str = Field(default="1g", description="Memory allocation ceiling.")
    pids_limit: int = Field(default=100, description="Maximum simultaneous process IDs allowed.")
    network_name: str = Field(default="replaysmith_sandbox_net", description="Isolated bridge network.")
    user: str = Field(default="1000:1000", description="Non-root user (UID:GID).")
    no_new_privileges: bool = Field(default=True, description="Prevent privilege escalation.")
    drop_capabilities: List[str] = Field(default_factory=lambda: ["ALL"], description="Linux capabilities dropped.")
    timeout_seconds: float = Field(default=60.0, description="Wall-clock execution timeout in seconds.")
    read_only_source: bool = Field(default=True, description="Mount application code read-only.")


class DockerSandboxResult(BaseModel):
    """Execution telemetry and exit metadata from container run."""
    exit_code: int = Field(..., description="Process exit code.")
    stdout: str = Field(default="", description="Captured stdout.")
    stderr: str = Field(default="", description="Captured stderr.")
    duration_seconds: float = Field(default=0.0, description="Execution duration in seconds.")
    timed_out: bool = Field(default=False, description="Whether execution was terminated due to timeout.")
    container_id: Optional[str] = Field(default=None, description="Container identifier.")


class DockerExecutionSandbox:
    """Manages secure, restricted Docker container execution for candidate patches."""

    def __init__(self, config: Optional[DockerSandboxConfig] = None) -> None:
        self.config = config or DockerSandboxConfig()

    @classmethod
    def is_docker_available(cls) -> bool:
        """Verify whether the docker CLI is present and the daemon is reachable."""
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

    def validate_workspace_path(self, workspace_path: Path) -> Path:
        """Enforce strict containment: workspace must not touch home or sensitive paths."""
        resolved = workspace_path.resolve()
        home = Path.home().resolve()
        if resolved == home or home in resolved.parents:
            # If temp directory happens to be inside home (like AppData\Local\Temp on Windows),
            # verify it is inside a designated Temp directory and not user root
            path_str = str(resolved).lower()
            if not ("temp" in path_str or "tmp" in path_str or "replay-smith" in path_str):
                raise ValueError(f"Prohibited workspace path inside user home: {resolved}")

        # Prohibit Docker socket or root filesystems
        if str(resolved) in ("/", "C:\\", "D:\\"):
            raise ValueError(f"Prohibited root mount path: {resolved}")

        return resolved

    async def ensure_network_exists(self) -> None:
        """Ensure isolated bridge network exists."""
        if not self.is_docker_available():
            raise RuntimeError("Docker is not available.")

        proc = await asyncio.create_subprocess_exec(
            "docker", "network", "create", self.config.network_name,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()

    async def start_candidate_server(
        self,
        workspace_path: Path,
        container_name_prefix: str = "replaysmith_cand",
        bug_mode: bool = True,
    ) -> Dict[str, Any]:
        """Launch the candidate application server inside a restricted sandbox container."""
        if not self.is_docker_available():
            raise RuntimeError("SANDBOX_UNAVAILABLE: Docker daemon is not accessible.")

        await self.ensure_network_exists()
        ws_resolved = self.validate_workspace_path(workspace_path)

        # Find relative source directory
        iso_src = ws_resolved / "src"
        if not iso_src.exists():
            iso_src = ws_resolved / "demo-shop" / "src"
        if not iso_src.exists():
            iso_src = ws_resolved

        # Find free host port
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("", 0))
            host_port = s.getsockname()[1]

        container_name = f"{container_name_prefix}_{host_port}"

        # Clean up any leftover container with the same name
        await self.stop_and_remove_container(container_name)

        # Build secure docker run arguments
        mount_flag = f"{iso_src.resolve()}:/app/src:ro" if self.config.read_only_source else f"{iso_src.resolve()}:/app/src:rw"
        cmd = [
            "docker", "run", "-d",
            "--name", container_name,
            "--network", self.config.network_name,
            "-p", f"127.0.0.1:{host_port}:8000",
            "-v", mount_flag,
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
            "--user", self.config.user,
            "--cpus", self.config.cpu_limit,
            "--memory", self.config.memory_limit,
            "--pids-limit", str(self.config.pids_limit),
            "-e", f"BUG_MODE={'true' if bug_mode else 'false'}",
            "-e", "ENVIRONMENT=testing",
            "-e", "DEMO_SHOP_DATABASE_URL=sqlite+aiosqlite:////tmp/demoshop_sandbox.db",
            "-e", "DATABASE_URL=sqlite+aiosqlite:////tmp/demoshop_sandbox.db",
        ]

        if self.config.no_new_privileges:
            cmd.extend(["--security-opt", "no-new-privileges:true"])

        for cap in self.config.drop_capabilities:
            cmd.extend(["--cap-drop", cap])

        cmd.append(self.config.image_name)

        logger.info("Starting candidate container %s on port %d...", container_name, host_port)
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()

        if proc.returncode != 0:
            err_msg = stderr.decode().strip()
            raise RuntimeError(f"Failed to launch candidate container '{container_name}': {err_msg}")

        container_id = stdout.decode().strip()[:12]
        base_url = f"http://127.0.0.1:{host_port}"

        # Wait for health check readiness
        ready = await self._wait_container_ready(base_url, timeout_seconds=20.0)
        if not ready:
            await self.stop_and_remove_container(container_name)
            raise RuntimeError(f"Candidate container '{container_name}' failed readiness check.")

        return {
            "container_name": container_name,
            "container_id": container_id,
            "host_port": host_port,
            "base_url": base_url,
        }

    async def _wait_container_ready(self, base_url: str, timeout_seconds: float = 20.0) -> bool:
        """Poll /health endpoint until application responds 200."""
        deadline = asyncio.get_event_loop().time() + timeout_seconds
        async with httpx.AsyncClient(timeout=1.5) as client:
            while asyncio.get_event_loop().time() < deadline:
                try:
                    resp = await client.get(f"{base_url}/health")
                    if resp.status_code == 200:
                        return True
                except Exception:
                    pass
                await asyncio.sleep(0.3)
        return False

    async def stop_and_remove_container(self, container_name: str) -> None:
        """Safely terminate and remove the ephemeral sandbox container."""
        if not self.is_docker_available():
            return
        proc = await asyncio.create_subprocess_exec(
            "docker", "rm", "-f", container_name,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()
        logger.info("Cleaned up sandbox container %s", container_name)

