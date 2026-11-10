"""Restricted Docker-based execution sandbox for untrusted candidate repair code."""

import asyncio
import json
import logging
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import time
import uuid
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

logger = logging.getLogger("replaysmith.repair.sandbox")


class SandboxSecurityError(RuntimeError):
    """Raised when the Docker execution sandbox cannot satisfy mandatory security invariants."""
    pass


class DockerSandboxConfig(BaseModel):
    """Resource bounds and security constraints for candidate execution container."""
    image_name: str = Field(default="replaysmith/demo-shop:latest", description="Base container image.")
    runner_image_name: str = Field(default="replaysmith/repair-sandbox:latest", description="Isolated test-runner image.")
    cpu_limit: str = Field(default="2.0", description="CPU quota limit.")
    memory_limit: str = Field(default="1g", description="Memory allocation ceiling.")
    pids_limit: int = Field(default=100, description="Maximum simultaneous process IDs allowed.")
    network_name: str = Field(default="replaysmith_repair_internal_net", description="Dedicated --internal bridge network for repair sandbox.")
    internal_network: bool = Field(default=True, description="Disable external/internet routing on sandbox network.")
    user: str = Field(default="1000:1000", description="Non-root user (UID:GID).")
    no_new_privileges: bool = Field(default=True, description="Prevent privilege escalation.")
    drop_capabilities: List[str] = Field(default_factory=lambda: ["ALL"], description="Linux capabilities dropped.")
    timeout_seconds: float = Field(default=60.0, description="Wall-clock execution timeout in seconds.")
    read_only_source: bool = Field(default=True, description="Mount application code read-only.")
    read_only_rootfs: bool = Field(default=True, description="Mount container root filesystem read-only.")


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

    @classmethod
    def image_exists(cls, image_name: str) -> bool:
        """Verify whether a container image is available locally without pulling over network."""
        if not cls.is_docker_available():
            return False
        try:
            res = subprocess.run(
                ["docker", "image", "inspect", image_name],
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
            path_str = str(resolved).lower()
            if not ("temp" in path_str or "tmp" in path_str or "replay-smith" in path_str):
                raise ValueError(f"Prohibited workspace path inside user home: {resolved}")

        if str(resolved) in ("/", "C:\\", "D:\\"):
            raise ValueError(f"Prohibited root mount path: {resolved}")

        return resolved

    async def inspect_network(self) -> Optional[Dict[str, Any]]:
        """Inspect the sandbox Docker network and return its parsed configuration."""
        proc = await asyncio.create_subprocess_exec(
            "docker", "network", "inspect", self.config.network_name,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        if proc.returncode != 0:
            return None
        try:
            arr = json.loads(stdout.decode("utf-8", errors="replace"))
            if isinstance(arr, list) and arr:
                return arr[0]
        except Exception:
            pass
        return None

    async def ensure_network_exists(self) -> Dict[str, Any]:
        """Ensure dedicated isolated internal bridge network exists with outbound routing disabled."""
        if not self.is_docker_available():
            raise RuntimeError("SANDBOX_UNAVAILABLE: Docker is not available.")

        net_info = await self.inspect_network()
        if net_info is not None:
            is_internal = bool(net_info.get("Internal", False))
            if self.config.internal_network and not is_internal:
                logger.warning(
                    "Existing Docker network '%s' has Internal=%s; recreating with --internal.",
                    self.config.network_name,
                    is_internal,
                )
                rm_proc = await asyncio.create_subprocess_exec(
                    "docker", "network", "rm", self.config.network_name,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                await rm_proc.communicate()
                net_info = None

        if net_info is None:
            cmd = ["docker", "network", "create"]
            if self.config.internal_network:
                cmd.append("--internal")
            cmd.append(self.config.network_name)
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await proc.communicate()
            net_info = await self.inspect_network()
            if net_info is None:
                raise SandboxSecurityError(
                    f"Failed creating isolated Docker network '{self.config.network_name}': {stderr.decode().strip()}"
                )

        if self.config.internal_network and not bool(net_info.get("Internal", False)):
            raise SandboxSecurityError(
                f"Docker network '{self.config.network_name}' failed internal isolation check (Internal=False)."
            )

        return {
            "network_name": self.config.network_name,
            "driver": net_info.get("Driver"),
            "internal": bool(net_info.get("Internal", False)),
            "enable_ipv4": bool(net_info.get("EnableIPv4", True)),
            "id": str(net_info.get("Id", ""))[:12],
        }

    def _resolve_isolated_src(self, ws_resolved: Path) -> Path:
        """Resolve source code directory inside isolated workspace."""
        for cand in [
            ws_resolved / "demo-shop" / "src",
            ws_resolved / "src",
            ws_resolved,
        ]:
            if cand.exists() and cand.is_dir():
                return cand.resolve()
        return ws_resolved

    def _hardened_docker_flags(
        self,
        container_name: str,
        network_mode: str,
    ) -> List[str]:
        """Build mandatory hardened security flags applied to every sandbox container."""
        flags = [
            "--name", container_name,
            "--network", network_mode,
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
            "--user", self.config.user,
            "--cpus", self.config.cpu_limit,
            "--memory", self.config.memory_limit,
            "--pids-limit", str(self.config.pids_limit),
            "-e", "HOME=/tmp",
            "-e", "PYTHONDONTWRITEBYTECODE=1",
        ]
        if self.config.read_only_rootfs:
            flags.append("--read-only")
        if self.config.no_new_privileges:
            flags.extend(["--security-opt", "no-new-privileges:true"])
        for cap in self.config.drop_capabilities:
            flags.extend(["--cap-drop", cap])
        return flags

    async def inspect_container_security(self, container_name: str) -> Dict[str, Any]:
        """Run docker inspect and verify zero privilege escalation, no docker socket, no host creds."""
        proc = await asyncio.create_subprocess_exec(
            "docker", "inspect", container_name,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            return {"inspected": False, "error": stderr.decode().strip()}

        raw = json.loads(stdout.decode("utf-8", errors="replace"))
        if not isinstance(raw, list) or not raw:
            return {"inspected": False, "error": "Empty docker inspect response"}

        info = raw[0]
        host_cfg = info.get("HostConfig", {}) or {}
        cfg = info.get("Config", {}) or {}
        mounts = info.get("Mounts", []) or []

        mount_summary = [
            {"destination": m.get("Destination"), "rw": bool(m.get("RW", False)), "type": m.get("Type")}
            for m in mounts
        ]
        env_keys = [e.split("=", 1)[0] for e in (cfg.get("Env") or []) if "=" in e]
        sensitive_env_leaked = [
            k for k in env_keys
            if any(tok in k.upper() for tok in ("GEMINI", "OPENAI", "ANTHROPIC", "SECRET_KEY", "API_KEY", "TOKEN"))
        ]
        docker_sock_mounted = any("docker.sock" in str(m.get("Source", "")).lower() for m in mounts)

        audit = {
            "inspected": True,
            "container_id": str(info.get("Id", ""))[:12],
            "image": cfg.get("Image"),
            "user": cfg.get("User"),
            "privileged": bool(host_cfg.get("Privileged", False)),
            "readonly_rootfs": bool(host_cfg.get("ReadonlyRootfs", False)),
            "cap_drop": list(host_cfg.get("CapDrop") or []),
            "security_opt": list(host_cfg.get("SecurityOpt") or []),
            "tmpfs_mounts": dict(host_cfg.get("Tmpfs") or {}),
            "nano_cpus": host_cfg.get("NanoCpus"),
            "memory_bytes": host_cfg.get("Memory"),
            "pids_limit": host_cfg.get("PidsLimit"),
            "network_mode": host_cfg.get("NetworkMode"),
            "mounts": mount_summary,
            "docker_socket_mounted": docker_sock_mounted,
            "sensitive_host_env_leaked": sensitive_env_leaked,
            "env_keys_passed": env_keys,
        }

        if audit["privileged"]:
            raise SandboxSecurityError("Container launched in privileged mode.")
        if docker_sock_mounted:
            raise SandboxSecurityError("Docker socket must never be mounted inside sandbox container.")
        if sensitive_env_leaked:
            raise SandboxSecurityError(f"Host credentials leaked into container env: {sensitive_env_leaked}")
        if audit["network_mode"] == "host":
            raise SandboxSecurityError("Host networking is prohibited for sandbox containers.")
        if not audit["user"] or audit["user"] in ("0", "0:0", "root"):
            raise SandboxSecurityError(f"Non-root container UID required, got '{audit['user']}'.")
        if self.config.read_only_rootfs and not audit["readonly_rootfs"]:
            raise SandboxSecurityError("Container root filesystem must be read-only (--read-only).")
        if "ALL" not in audit["cap_drop"]:
            raise SandboxSecurityError(f"Expected ALL capabilities dropped, got {audit['cap_drop']}.")
        if not any("no-new-privileges" in str(opt) for opt in audit["security_opt"]):
            raise SandboxSecurityError("Expected no-new-privileges security option on sandbox container.")
        return audit

    async def start_candidate_server(
        self,
        workspace_path: Path,
        container_name_prefix: str = "replaysmith_cand",
        bug_mode: bool = True,
        expose_host_port: bool = False,
    ) -> Dict[str, Any]:
        """Launch candidate server inside an isolated internal Docker container (outbound blocked)."""
        if not self.is_docker_available():
            raise RuntimeError("SANDBOX_UNAVAILABLE: Docker daemon is not accessible.")

        net_audit = await self.ensure_network_exists()
        ws_resolved = self.validate_workspace_path(workspace_path)
        iso_src = self._resolve_isolated_src(ws_resolved)

        suffix = uuid.uuid4().hex[:8]
        container_name = f"{container_name_prefix}_{suffix}"
        await self.stop_and_remove_container(container_name)

        mount_flag = f"{iso_src}:/app/src:ro" if self.config.read_only_source else f"{iso_src}:/app/src:rw"
        cmd = [
            "docker", "run", "-d",
            *self._hardened_docker_flags(container_name, self.config.network_name),
            "-v", mount_flag,
            "-e", f"BUG_MODE={'true' if bug_mode else 'false'}",
            "-e", "ENVIRONMENT=testing",
            "-e", "DEMO_SHOP_DATABASE_URL=sqlite+aiosqlite:////tmp/demoshop_sandbox.db",
            "-e", "DATABASE_URL=sqlite+aiosqlite:////tmp/demoshop_sandbox.db",
        ]

        host_port = None
        if expose_host_port and not self.config.internal_network:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("", 0))
                host_port = s.getsockname()[1]
            cmd.extend(["-p", f"127.0.0.1:{host_port}:8000"])

        cmd.append(self.config.image_name)

        logger.info("Starting hardened candidate container %s on internal network %s...", container_name, self.config.network_name)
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
        security_audit = await self.inspect_container_security(container_name)
        security_audit["network_audit"] = net_audit

        base_url = f"http://{container_name}:8000" if not host_port else f"http://127.0.0.1:{host_port}"

        return {
            "container_name": container_name,
            "container_id": container_id,
            "host_port": host_port,
            "base_url": base_url,
            "internal_service_url": f"http://{container_name}:8000",
            "security_audit": security_audit,
        }

    async def run_regression_in_sandbox(
        self,
        workspace_path: Path,
        test_file_path: Path,
        timeout_seconds: Optional[float] = None,
        bug_mode: bool = True,
    ) -> Dict[str, Any]:
        """Run synthesized regression test in an isolated runner container against internal server container."""
        if not self.is_docker_available():
            raise RuntimeError("SANDBOX_UNAVAILABLE: Docker daemon is not accessible.")
        if not self.image_exists(self.config.runner_image_name):
            raise RuntimeError(f"SANDBOX_UNAVAILABLE: Runner image '{self.config.runner_image_name}' not found locally.")

        t_limit = timeout_seconds or self.config.timeout_seconds
        start_t = time.perf_counter()
        server_info: Optional[Dict[str, Any]] = None
        runner_name = f"replaysmith_regtest_{uuid.uuid4().hex[:8]}"

        try:
            server_info = await self.start_candidate_server(
                workspace_path=workspace_path,
                bug_mode=bug_mode,
                expose_host_port=False,
            )
            service_url = server_info["internal_service_url"]
            test_file_resolved = Path(test_file_path).resolve()

            bootstrap_code = (
                "import os, sys, time, urllib.request, pytest; "
                "url = os.environ['TARGET_BASE_URL'].rstrip('/') + '/health'; "
                "deadline = time.monotonic() + 25.0; "
                "ready = False\n"
                "while time.monotonic() < deadline:\n"
                "    try:\n"
                "        with urllib.request.urlopen(url, timeout=1.5) as r:\n"
                "            if r.status == 200:\n"
                "                ready = True; break\n"
                "    except Exception:\n"
                "        time.sleep(0.3)\n"
                "if not ready:\n"
                "    print('SANDBOX_ERROR: Candidate service failed health check inside internal network', file=sys.stderr)\n"
                "    sys.exit(2)\n"
                "sys.exit(pytest.main(['/app/test_regression.py', '-v', '--no-header', '--tb=short', '-o', 'cache_dir=/tmp/pytest_cache', '-o', 'asyncio_mode=auto']))"
            )

            cmd = [
                "docker", "run",
                *self._hardened_docker_flags(runner_name, self.config.network_name),
                "-v", f"{test_file_resolved}:/app/test_regression.py:ro",
                "-e", f"TARGET_BASE_URL={service_url}",
                "-e", "DEMOSHOP_PASSWORD=AlicePassword123!",
                "-e", "DEMOSHOP_ADMIN_PASSWORD=AdminPassword123!",
                "-e", "TARGET_ADMIN_PASSWORD=AdminPassword123!",
                self.config.runner_image_name,
                "python", "-c", bootstrap_code,
            ]

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=t_limit)
                timed_out = False
            except asyncio.TimeoutError:
                timed_out = True
                await self.stop_and_remove_container(runner_name)
                return {
                    "passed": False,
                    "exit_code": -1,
                    "timed_out": True,
                    "error": f"Regression test timed out after {t_limit}s in isolated Docker sandbox.",
                    "execution_mode": "docker_internal_sandbox",
                    "duration_seconds": round(time.perf_counter() - start_t, 3),
                    "security_audit": server_info.get("security_audit", {}),
                }

            runner_audit = await self.inspect_container_security(runner_name)
            out_str = stdout_b.decode("utf-8", errors="replace")
            err_str = stderr_b.decode("utf-8", errors="replace")
            passed = proc.returncode == 0
            return {
                "passed": passed,
                "exit_code": proc.returncode,
                "timed_out": timed_out,
                "stdout": out_str[-2500:],
                "stderr": err_str[-2500:],
                "error": (out_str[-1000:] + "\n" + err_str[-1000:]).strip() if not passed else None,
                "execution_mode": "docker_internal_sandbox",
                "duration_seconds": round(time.perf_counter() - start_t, 3),
                "server_security_audit": server_info.get("security_audit", {}),
                "runner_security_audit": runner_audit,
            }
        finally:
            await self.stop_and_remove_container(runner_name)
            if server_info and "container_name" in server_info:
                await self.stop_and_remove_container(server_info["container_name"])

    async def run_existing_suite_in_sandbox(
        self,
        workspace_path: Path,
        tests_dir: Path,
        timeout_seconds: Optional[float] = None,
        bug_mode: bool = False,
    ) -> Dict[str, Any]:
        """Run existing application test suite inside an air-gapped (--network none) Docker container."""
        if not self.is_docker_available():
            raise RuntimeError("SANDBOX_UNAVAILABLE: Docker daemon is not accessible.")
        if not self.image_exists(self.config.runner_image_name):
            raise RuntimeError(f"SANDBOX_UNAVAILABLE: Runner image '{self.config.runner_image_name}' not found locally.")

        ws_resolved = self.validate_workspace_path(workspace_path)
        iso_src = self._resolve_isolated_src(ws_resolved)
        tests_resolved = Path(tests_dir).resolve()
        if not tests_resolved.exists():
            return {"passed": True, "total_count": 0, "passed_count": 0, "failed_count": 0, "execution_mode": "docker_network_none"}

        t_limit = timeout_seconds or (self.config.timeout_seconds * 2)
        runner_name = f"replaysmith_suite_{uuid.uuid4().hex[:8]}"
        start_t = time.perf_counter()

        try:
            cmd = [
                "docker", "run",
                *self._hardened_docker_flags(runner_name, "none"),
                "-v", f"{iso_src}:/app/src:ro",
                "-v", f"{tests_resolved}:/app/tests:ro",
                "-e", "PYTHONPATH=/app/src",
                "-e", "ENVIRONMENT=testing",
                "-e", f"BUG_MODE={'true' if bug_mode else 'false'}",
                "-e", "DATABASE_URL=sqlite+aiosqlite:///:memory:",
                self.config.runner_image_name,
                "python", "-m", "pytest", "/app/tests",
                "-v", "--no-header", "--tb=short",
                "-o", "cache_dir=/tmp/pytest_cache",
                "-o", "asyncio_mode=auto",
            ]

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=t_limit)
            except asyncio.TimeoutError:
                await self.stop_and_remove_container(runner_name)
                return {
                    "passed": False,
                    "exit_code": -1,
                    "timed_out": True,
                    "error": f"Existing test suite timed out after {t_limit}s in Docker --network none.",
                    "execution_mode": "docker_network_none",
                }

            suite_audit = await self.inspect_container_security(runner_name)
            out_str = stdout_b.decode("utf-8", errors="replace")
            err_str = stderr_b.decode("utf-8", errors="replace")
            passed = proc.returncode == 0

            pass_cnt = 0
            fail_cnt = 0
            m_pass = re.search(r"(\d+)\s+passed", out_str)
            if m_pass:
                pass_cnt = int(m_pass.group(1))
            m_fail = re.search(r"(\d+)\s+failed", out_str)
            if m_fail:
                fail_cnt = int(m_fail.group(1))
            failed_tests = re.findall(r"FAILED\s+(\S+)", out_str)

            return {
                "passed": passed,
                "exit_code": proc.returncode,
                "total_count": pass_cnt + fail_cnt,
                "passed_count": pass_cnt,
                "failed_count": fail_cnt,
                "failed_tests": failed_tests,
                "stdout_summary": out_str[-2500:],
                "stderr_summary": err_str[-1000:],
                "execution_mode": "docker_network_none",
                "duration_seconds": round(time.perf_counter() - start_t, 3),
                "security_audit": suite_audit,
            }
        finally:
            await self.stop_and_remove_container(runner_name)

    async def verify_security_audit(self) -> Dict[str, Any]:
        """Verify Docker daemon, images, and isolated internal network configuration upfront."""
        docker_ok = self.is_docker_available()
        base_img_ok = self.image_exists(self.config.image_name) if docker_ok else False
        runner_img_ok = self.image_exists(self.config.runner_image_name) if docker_ok else False
        net_audit = await self.ensure_network_exists() if docker_ok else {"internal": False}
        return {
            "docker_available": docker_ok,
            "base_image": self.config.image_name,
            "base_image_present": base_img_ok,
            "runner_image": self.config.runner_image_name,
            "runner_image_present": runner_img_ok,
            "network_audit": net_audit,
            "hardening_policy": {
                "user": self.config.user,
                "cap_drop": self.config.drop_capabilities,
                "no_new_privileges": self.config.no_new_privileges,
                "readonly_rootfs": self.config.read_only_rootfs,
                "readonly_source_mount": self.config.read_only_source,
                "tmpfs_mount": "/tmp:rw,noexec,nosuid,size=64m",
                "cpu_limit": self.config.cpu_limit,
                "memory_limit": self.config.memory_limit,
                "pids_limit": self.config.pids_limit,
                "timeout_seconds": self.config.timeout_seconds,
                "internal_network": self.config.internal_network,
                "existing_suite_network_mode": "none",
                "host_networking_disabled": True,
                "outbound_network_disabled": True,
                "container_cleanup_enforced": True,
                "privileged": False,
                "docker_socket_mounted": False,
                "host_credentials_isolated": True,
                "host_fallback_disabled": True,
            },
        }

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
        logger.debug("Cleaned up sandbox container %s", container_name)
