"""Execution adapters for capturing line-level coverage during test or workflow runs."""

import logging
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import httpx

from replaysmith.engine.localization.collector.coverage_collector import CoverageCollector
from replaysmith.engine.localization.models import (
    CoverageCollectionStatus,
    TestExecutionCoverage,
    TestExecutionOutcome,
)

logger = logging.getLogger("replaysmith.localization.adapter")


class TargetCoverageAdapter:
    """Interacts with target application administrative endpoints to capture remote runtime coverage.
    
    Supports both synchronous and asynchronous operations against target endpoints:
      - POST /api/v1/admin/coverage/start
      - POST /api/v1/admin/coverage/stop
      - GET  /api/v1/admin/coverage/status
    """

    def __init__(
        self,
        base_url: str,
        collector: Optional[CoverageCollector] = None,
        timeout: float = 15.0,
        admin_email: Optional[str] = "admin@demoshop.internal",
        admin_password: Optional[str] = "AdminPassword123!",
        admin_token: Optional[str] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.collector = collector or CoverageCollector()
        self.timeout = timeout
        self.admin_email = admin_email
        self.admin_password = admin_password
        self.admin_token = admin_token
        self.active_session_id: Optional[str] = None

    def _get_headers(self) -> Dict[str, str]:
        headers: Dict[str, str] = {}
        if self.admin_token:
            headers["Authorization"] = f"Bearer {self.admin_token}"
        elif self.admin_email and self.admin_password:
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    resp = client.post(
                        f"{self.base_url}/api/v1/auth/login",
                        json={"email": self.admin_email, "password": self.admin_password},
                    )
                    if resp.status_code == 200:
                        data = resp.json().get("data", {})
                        self.admin_token = data.get("access_token")
                        if self.admin_token:
                            headers["Authorization"] = f"Bearer {self.admin_token}"
            except Exception as exc:
                logger.warning("Could not auto-authenticate for coverage admin endpoints: %s", exc)
        return headers

    async def _aget_headers(self) -> Dict[str, str]:
        headers: Dict[str, str] = {}
        if self.admin_token:
            headers["Authorization"] = f"Bearer {self.admin_token}"
        elif self.admin_email and self.admin_password:
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    resp = await client.post(
                        f"{self.base_url}/api/v1/auth/login",
                        json={"email": self.admin_email, "password": self.admin_password},
                    )
                    if resp.status_code == 200:
                        data = resp.json().get("data", {})
                        self.admin_token = data.get("access_token")
                        if self.admin_token:
                            headers["Authorization"] = f"Bearer {self.admin_token}"
            except Exception as exc:
                logger.warning("Could not async auto-authenticate for coverage admin endpoints: %s", exc)
        return headers

    # Synchronous methods
    def check_status(self) -> Dict[str, Any]:
        """Query coverage availability and active status on target."""
        url = f"{self.base_url}/api/v1/admin/coverage/status"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.get(url, headers=self._get_headers())
                if resp.status_code == 200:
                    return resp.json()
                return {"available": False, "active": False, "error": f"HTTP {resp.status_code}"}
        except Exception as exc:
            logger.warning("Failed checking coverage status on %s: %s", url, exc)
            return {"available": False, "active": False, "error": str(exc)}

    def start_coverage(self, session_id: Optional[str] = None, force: bool = False) -> bool:
        """Signal target application to start in-process coverage recording with optional session ID."""
        url = f"{self.base_url}/api/v1/admin/coverage/start"
        payload: Dict[str, Any] = {}
        if session_id:
            payload["session_id"] = session_id
        if force:
            payload["force"] = True
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, json=payload, headers=self._get_headers())
                if resp.status_code == 200:
                    data = resp.json()
                    inner = data.get("data", data)
                    self.active_session_id = inner.get("session_id") or session_id
                    return inner.get("active") is True or data.get("status") in ("success", "active", "already_active", "started")
                logger.warning("Target coverage start returned HTTP %s: %s", resp.status_code, resp.text)
                return False
        except Exception as exc:
            logger.error("Failed to start coverage on target %s: %s", url, exc)
            return False

    def stop_coverage(self, session_id: Optional[str] = None) -> Dict[str, Any]:
        """Signal target application to stop coverage recording and return executed statements."""
        url = f"{self.base_url}/api/v1/admin/coverage/stop"
        target_sid = session_id or self.active_session_id
        payload: Dict[str, Any] = {}
        if target_sid:
            payload["session_id"] = target_sid
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, json=payload, headers=self._get_headers())
                self.active_session_id = None
                if resp.status_code == 200:
                    return resp.json()
                logger.warning("Target coverage stop returned HTTP %s: %s", resp.status_code, resp.text)
                return {"status": "error", "message": f"HTTP {resp.status_code}"}
        except Exception as exc:
            self.active_session_id = None
            logger.error("Failed to stop coverage on target %s: %s", url, exc)
            return {"status": "error", "message": str(exc)}

    # Asynchronous methods
    async def astart_coverage(self, session_id: Optional[str] = None, force: bool = False) -> bool:
        """Asynchronously signal target application to start coverage."""
        url = f"{self.base_url}/api/v1/admin/coverage/start"
        payload: Dict[str, Any] = {}
        if session_id:
            payload["session_id"] = session_id
        if force:
            payload["force"] = True
        try:
            headers = await self._aget_headers()
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(url, json=payload, headers=headers)
                if resp.status_code == 200:
                    data = resp.json()
                    inner = data.get("data", data)
                    self.active_session_id = inner.get("session_id") or session_id
                    return inner.get("active") is True or data.get("status") in ("success", "active", "already_active", "started")
                return False
        except Exception as exc:
            logger.error("Async coverage start failed: %s", exc)
            return False

    async def astop_coverage(self, session_id: Optional[str] = None) -> Dict[str, Any]:
        """Asynchronously signal target application to stop coverage and return data."""
        url = f"{self.base_url}/api/v1/admin/coverage/stop"
        target_sid = session_id or self.active_session_id
        payload: Dict[str, Any] = {}
        if target_sid:
            payload["session_id"] = target_sid
        try:
            headers = await self._aget_headers()
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(url, json=payload, headers=headers)
                self.active_session_id = None
                if resp.status_code == 200:
                    return resp.json()
                return {"status": "error", "message": f"HTTP {resp.status_code}"}
        except Exception as exc:
            self.active_session_id = None
            logger.error("Async coverage stop failed: %s", exc)
            return {"status": "error", "message": str(exc)}

    def execute_and_collect(
        self,
        execution_id: str,
        test_name: str,
        execution_fn: Callable[[], Any],
        test_type: str = "test",
        source_revision: str = "unknown",
        application_variant: str = "buggy",
        environment_id: str = "docker",
    ) -> Tuple[Any, TestExecutionCoverage]:
        """Wrap a test execution function with remote coverage collection and record results."""
        started = self.start_coverage()
        if not started:
            logger.warning("Remote coverage could not be started for test '%s'", test_name)

        outcome = TestExecutionOutcome.PASSED
        exit_code = 0
        result = None

        try:
            result = execution_fn()
        except AssertionError as exc:
            outcome = TestExecutionOutcome.FAILED
            exit_code = 1
            result = exc
        except Exception as exc:
            outcome = TestExecutionOutcome.ERROR
            exit_code = 2
            result = exc

        cov_resp = self.stop_coverage()
        raw_cov_data = cov_resp.get("data", {})

        exec_cov = self.collector.build_test_execution_coverage(
            execution_id=execution_id,
            test_name=test_name,
            outcome=outcome,
            raw_coverage_data=raw_cov_data,
            test_type=test_type,
            source_revision=source_revision,
            application_variant=application_variant,
            environment_id=environment_id,
            exit_code=exit_code,
        )

        return result, exec_cov


class LocalCoverageAdapter:
    """Executes code or tests locally within the current Python environment or subprocess under coverage.py."""

    def __init__(
        self,
        source_paths: Optional[List[str]] = None,
        collector: Optional[CoverageCollector] = None,
    ) -> None:
        self.source_paths = source_paths or []
        self.collector = collector or CoverageCollector()

    def run_callable_with_coverage(
        self,
        execution_id: str,
        test_name: str,
        target_fn: Callable[[], Any],
        test_type: str = "unit",
        source_revision: str = "local",
        application_variant: str = "standard",
    ) -> Tuple[Any, TestExecutionCoverage]:
        """Run a Python callable under in-process coverage.py and extract line executions."""
        try:
            import coverage
        except ImportError:
            raise RuntimeError("coverage package must be installed to use LocalCoverageAdapter")

        cov = coverage.Coverage(source=self.source_paths or None)
        cov.start()

        outcome = TestExecutionOutcome.PASSED
        exit_code = 0
        result = None

        try:
            result = target_fn()
        except AssertionError as exc:
            outcome = TestExecutionOutcome.FAILED
            exit_code = 1
            result = exc
        except Exception as exc:
            outcome = TestExecutionOutcome.ERROR
            exit_code = 2
            result = exc
        finally:
            cov.stop()

        cov_data = cov.get_data()
        raw_dict: Dict[str, List[int]] = {}
        for f in cov_data.measured_files():
            lines = cov_data.lines(f) or []
            raw_dict[f] = lines

        exec_cov = self.collector.build_test_execution_coverage(
            execution_id=execution_id,
            test_name=test_name,
            outcome=outcome,
            raw_coverage_data={"files": raw_dict},
            test_type=test_type,
            source_revision=source_revision,
            application_variant=application_variant,
            environment_id="local-process",
            exit_code=exit_code,
        )

        return result, exec_cov

    def run_pytest_with_coverage(
        self,
        execution_id: str,
        test_name: str,
        test_target: Union[str, Path],
        test_type: str = "test",
        source_revision: str = "local",
        application_variant: str = "standard",
        timeout: float = 60.0,
    ) -> TestExecutionCoverage:
        """Run a pytest test file under subprocess coverage and collect executed lines."""
        with tempfile.NamedTemporaryFile(suffix=".coverage", delete=False) as tmp_cov:
            cov_file_path = tmp_cov.name

        try:
            cmd = [
                sys.executable,
                "-m",
                "coverage",
                "run",
                f"--data-file={cov_file_path}",
                "-m",
                "pytest",
                str(test_target),
                "-q",
            ]

            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
            )

            outcome = TestExecutionOutcome.PASSED if proc.returncode == 0 else TestExecutionOutcome.FAILED
            exit_code = proc.returncode

            exec_cov = self.collector.build_test_execution_coverage(
                execution_id=execution_id,
                test_name=test_name,
                outcome=outcome,
                coverage_file=cov_file_path,
                test_type=test_type,
                source_revision=source_revision,
                application_variant=application_variant,
                environment_id="subprocess",
                exit_code=exit_code,
                metadata={"stdout": proc.stdout[:2000], "stderr": proc.stderr[:2000]},
            )
            return exec_cov
        finally:
            if Path(cov_file_path).exists():
                try:
                    Path(cov_file_path).unlink()
                except OSError:
                    pass
