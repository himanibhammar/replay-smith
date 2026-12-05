"""Host-side stage runners shared by the T4 overfitting demo and the ValidationEngine.

These start DemoShop from an arbitrary workspace (``<ws>/src``) in a local uvicorn process and
run pytest files against it. Evaluator-side files (held-out tests) are executed from their
evaluator location and are NEVER copied into the workspace.
"""
from __future__ import annotations

import contextlib
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


@dataclass
class PytestOutcome:
    passed: int
    failed: int
    errors: int
    skipped: int
    returncode: int
    duration_s: float
    tail: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and self.failed == 0 and self.errors == 0 and self.passed > 0


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _parse(out: str) -> dict:
    import re

    res = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    for n, k in re.findall(r"(\d+) (passed|failed|error|errors|skipped)", out.splitlines()[-1] if out.strip() else ""):
        res["errors" if k.startswith("error") else k] = int(n)
    return res


def _env(workspace: Path, bug_mode: bool, db: Path) -> dict:
    env = dict(os.environ)
    env.update(PYTHONPATH=str(workspace / "src"), BUG_MODE="true" if bug_mode else "false",
               DATABASE_URL=f"sqlite+aiosqlite:///{db.as_posix()}", PYTHONIOENCODING="utf-8")
    return env


@contextlib.contextmanager
def run_target(workspace: Path, bug_mode: bool, startup_s: float = 40.0) -> Iterator[str]:
    """Start DemoShop from ``workspace/src``; yield its base URL; always terminate."""
    port = _free_port()
    tmp = tempfile.mkdtemp(prefix="vt_")
    log = open(Path(tmp) / "uvicorn.log", "wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "demo_shop.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=tmp, env=_env(workspace, bug_mode, Path(tmp) / "t.db"), stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + startup_s
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"target exited early: {(Path(tmp) / 'uvicorn.log').read_text(errors='replace')[-400:]}")
            try:
                urllib.request.urlopen(base + "/api/v1/products", timeout=1)
                break
            except Exception:
                time.sleep(0.5)
        else:
            raise RuntimeError("target did not start")
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:
            proc.kill()
        log.close()


def _ini() -> str:
    d = Path(tempfile.mkdtemp(prefix="vt_ini_"))
    (d / "pytest.ini").write_text("[pytest]" + chr(10) + "asyncio_mode = auto" + chr(10) + "asyncio_default_fixture_loop_scope = function" + chr(10), encoding="utf-8")
    return str(d / "pytest.ini")


def _run_pytest(args: list[str], cwd: Path, env: dict, timeout: float) -> PytestOutcome:
    t0 = time.monotonic()
    try:
        p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--no-header", *args],
                           cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
        out, rc = p.stdout + p.stderr, p.returncode
    except subprocess.TimeoutExpired as e:
        out, rc = f"TIMEOUT after {timeout}s\n{e.stdout or ''}", 124
    c = _parse(out)
    return PytestOutcome(c["passed"], c["failed"], c["errors"], c["skipped"], rc, round(time.monotonic() - t0, 2), out[-1500:])


def run_test_file(test_file: Path, base_url: str, workspace: Path, bug_mode: bool, timeout: float = 300) -> PytestOutcome:
    """Run ONE test file (visible synthesized or evaluator held-out) against a live target."""
    env = _env(workspace, bug_mode, Path(tempfile.gettempdir()) / "unused.db")
    env["TARGET_BASE_URL"] = base_url
    # DemoShop SEED test credentials (public in demo-shop/src/demo_shop/seed.py); synthesized tests require them via env
    env.setdefault("DEMOSHOP_PASSWORD", "AlicePassword123!")
    env.setdefault("DEMOSHOP_ADMIN_PASSWORD", "AdminPassword123!")
    # isolated cwd + rootdir: no repo pytest.ini (basetemp etc.), no conftest pickup from the workspace
    with tempfile.TemporaryDirectory(prefix="vt_run_") as cwd:
        return _run_pytest(["-c", _ini(), "--rootdir", cwd, "--confcutdir", str(Path(test_file).parent), str(test_file)], Path(cwd), env, timeout)


def run_suite(workspace: Path, bug_mode: bool, timeout: float = 600) -> PytestOutcome:
    """Run the workspace's own DemoShop tests in-process (workspace/tests)."""
    env = _env(workspace, bug_mode, Path(tempfile.gettempdir()) / f"suite_{os.getpid()}.db")
    return _run_pytest(["-c", _ini(), "--rootdir", str(workspace), "tests"], workspace, env, timeout)
