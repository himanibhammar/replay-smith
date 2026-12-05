"""Runs synthesized pytest test files in subprocesses with environment control."""

import asyncio
import logging
import os
from pathlib import Path
import re
import sys
import time
from typing import Dict, Optional
import uuid

from replaysmith.engine.synthesis.models.verification import SingleRunResult

logger = logging.getLogger("replaysmith.synthesis.runner")


class TestRunner:
    """Executes pytest test scripts in isolated subprocesses."""

    __test__ = False

    def __init__(self, python_executable: Optional[str] = None) -> None:
        self.python_executable = python_executable or sys.executable

    async def run_test(
        self,
        test_file_path: Path,
        target_base_url: str,
        variant: str,
        iteration: int = 0,
        extra_env: Optional[Dict[str, str]] = None,
        timeout_seconds: float = 60.0,
    ) -> SingleRunResult:
        """Execute a single test run against a running target environment.

        Args:
            test_file_path: Absolute path to Python test file.
            target_base_url: Base URL of the target application.
            variant: "buggy" or "fixed".
            iteration: 0-based repeat iteration index.
            extra_env: Additional environment variables.
            timeout_seconds: Process execution timeout.

        Returns:
            SingleRunResult instance.
        """
        run_id = f"run-{variant[:3]}-{uuid.uuid4().hex[:8]}"
        env = os.environ.copy()
        env["TARGET_BASE_URL"] = target_base_url.rstrip("/")
        if extra_env:
            env.update(extra_env)

        # Include repo roots in PYTHONPATH so fixtures can resolve if needed
        repo_root = str(Path(__file__).resolve().parent.parent.parent.parent.parent.parent)
        backend_src = str(Path(__file__).resolve().parent.parent.parent.parent)
        demoshop_src = os.path.join(repo_root, "demo-shop", "src")
        existing_pythonpath = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = os.pathsep.join(
            filter(None, [existing_pythonpath, backend_src, demoshop_src, repo_root])
        )

        # Provide execution credentials in environment for subprocess test execution
        if "DEMOSHOP_PASSWORD" not in env:
            env["DEMOSHOP_PASSWORD"] = "AlicePassword123!"
        if "DEMOSHOP_ADMIN_PASSWORD" not in env:
            env["DEMOSHOP_ADMIN_PASSWORD"] = "AdminPassword123!"
        if "TARGET_ADMIN_PASSWORD" not in env:
            env["TARGET_ADMIN_PASSWORD"] = "AdminPassword123!"

        start_time = time.perf_counter()

        cmd = [
            self.python_executable,
            "-m",
            "pytest",
            str(test_file_path),
            "-v",
            "--no-header",
            "--tb=short",
            "-o",
            "asyncio_mode=auto",
            # Pin rootdir/confcutdir to the test's own folder. Without an ini file above it, pytest 8 on Windows
            # can pick a drive root and fail collection with PermissionError on a junction (e.g. "C:\Documents
            # and Settings"), which the verifier then misreads as a failing test (FALSE_FAILURE on both variants).
            "--rootdir",
            str(Path(test_file_path).resolve().parent),
            "--confcutdir",
            str(Path(test_file_path).resolve().parent),
            "-p",
            "no:cacheprovider",
        ]

        logger.debug("Executing test command: %s (variant=%s, iter=%d)", " ".join(cmd), variant, iteration)

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                proc.communicate(),
                timeout=timeout_seconds,
            )
            duration = round(time.perf_counter() - start_time, 3)
            stdout = stdout_bytes.decode("utf-8", errors="replace")
            stderr = stderr_bytes.decode("utf-8", errors="replace")
            exit_code = proc.returncode or 0

            passed = (exit_code == 0)
            failed_assertion, failure_reason = self._extract_failure_details(stdout)

            return SingleRunResult(
                run_id=run_id,
                variant=variant,
                iteration=iteration,
                passed=passed,
                exit_code=exit_code,
                duration_seconds=duration,
                stdout=stdout,
                stderr=stderr,
                failed_assertion=failed_assertion,
                failure_reason=failure_reason,
                environment_info={
                    "target_base_url": target_base_url,
                    "command": " ".join(cmd),
                },
            )

        except asyncio.TimeoutError:
            duration = round(time.perf_counter() - start_time, 3)
            return SingleRunResult(
                run_id=run_id,
                variant=variant,
                iteration=iteration,
                passed=False,
                exit_code=-1,
                duration_seconds=duration,
                stdout="",
                stderr=f"Test execution timed out after {timeout_seconds}s",
                failed_assertion=None,
                failure_reason="Execution timeout",
                environment_info={"target_base_url": target_base_url},
            )
        except Exception as exc:
            duration = round(time.perf_counter() - start_time, 3)
            return SingleRunResult(
                run_id=run_id,
                variant=variant,
                iteration=iteration,
                passed=False,
                exit_code=-2,
                duration_seconds=duration,
                stdout="",
                stderr=f"Process launch error: {str(exc)}",
                failed_assertion=None,
                failure_reason=f"Subprocess error: {str(exc)}",
                environment_info={"target_base_url": target_base_url},
            )

    def _extract_failure_details(self, stdout: str) -> tuple[Optional[str], Optional[str]]:
        """Extract failed assertion expression and message from pytest output."""
        failed_assertion: Optional[str] = None
        failure_reason: Optional[str] = None

        for line in stdout.splitlines():
            line_str = line.strip()
            if line_str.startswith("E   assert ") or line_str.startswith("E       assert "):
                failed_assertion = line_str.replace("E   ", "").replace("E       ", "")
            elif "Assertion failed:" in line_str:
                failure_reason = line_str.split("Assertion failed:")[-1].strip()
            elif line_str.startswith("E   AssertionError:") or line_str.startswith("E       AssertionError:"):
                failure_reason = line_str.split("AssertionError:")[-1].strip()

        if not failure_reason and failed_assertion:
            failure_reason = failed_assertion

        return failed_assertion, failure_reason
