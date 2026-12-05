"""Run the existing replay engine against DemoShop served from an arbitrary workspace.

Reuses ReplayOrchestrator / WorkflowIngestionService / WorkflowValueAnalyzer unchanged; only the
target environment is new (LocalProcessEnvironmentAdapter subclass pointing at ``<workspace>/src``).
The replay target registry only authorizes http://127.0.0.1:8001, so runs are serialized on that port.
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from replaysmith.engine.ingestion.services.ingestion_service import WorkflowIngestionService
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.rebinding.analysis.workflow_value_analyzer import WorkflowValueAnalyzer
from replaysmith.engine.replay.analysis.replay_orchestrator import ReplayOrchestrator
from replaysmith.engine.replay.environment.local_adapter import LocalProcessEnvironmentAdapter
from replaysmith.engine.replay.executor.secret_provider import InMemorySecretProvider
from replaysmith.engine.replay.models.configuration import ReplayConfiguration

ORIGIN = "http://127.0.0.1:8001"


class WorkspaceProcessEnvironment(LocalProcessEnvironmentAdapter):
    """LocalProcessEnvironmentAdapter that serves ``<workspace>/src`` with a private SQLite file."""

    def __init__(self, workspace: Path, port: int = 8001, force_bug_mode: Optional[bool] = None) -> None:
        super().__init__(port=port)
        self.workspace = Path(workspace)
        # BUG-002/003 live in the source (injected patch), so BUG_MODE must stay off for them.
        self.force_bug_mode = force_bug_mode
        self._tmp = tempfile.mkdtemp(prefix="wsenv_")
        self._log = None

    async def start(self, bug_mode: bool = False) -> str:
        if self.force_bug_mode is not None:
            bug_mode = self.force_bug_mode
        self._bug_mode = bug_mode
        await self.stop()
        env = os.environ.copy()
        env.update(BUG_MODE="true" if bug_mode else "false", ENVIRONMENT="testing", PYTHONPATH=str(self.workspace / "src"),
                   DATABASE_URL=f"sqlite+aiosqlite:///{Path(self._tmp, 'e.db').as_posix()}")
        self._log = open(Path(self._tmp, "uvicorn.log"), "wb")
        self._proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "uvicorn", "demo_shop.main:app", "--host", self.host, "--port", str(self.port),
            "--log-level", "warning", env=env, cwd=self._tmp, stdout=self._log, stderr=asyncio.subprocess.STDOUT)
        return self.base_url

    async def stop(self) -> None:
        await super().stop()
        if self._log:
            self._log.close()
            self._log = None


@dataclass
class ReplayOutcome:
    assessment: str
    exec_status: str
    category: Optional[str] = None
    http_status: Optional[int] = None
    failing_step: Optional[int] = None
    failing_path: Optional[str] = None
    error_pattern: Optional[str] = None
    structural_hash: Optional[str] = None

    @property
    def reproduced(self) -> bool:
        return self.assessment == "REPRODUCED"


async def ingest_har(har_path: Path, store_dir: Path, name: str):
    store = WorkflowArtifactStore(base_dir=store_dir)
    res = WorkflowIngestionService(store=store).ingest_har(Path(har_path).read_text(encoding="utf-8"), name=name, persist=True)
    _, template = WorkflowValueAnalyzer(artifact_store=store).analyze_by_id(res.workflow_id, persist=True)
    return store, template


async def replay_once(store, template, workspace: Path, bug_mode: bool, tag: str, password: str = "AlicePassword123!") -> ReplayOutcome:
    env = WorkspaceProcessEnvironment(workspace)
    await env.prepare()
    await env.start(bug_mode=bug_mode)
    try:
        if not await env.wait_ready(timeout_seconds=40):
            raise RuntimeError("workspace target not ready: " + Path(env._tmp, "uvicorn.log").read_text(errors="replace")[-400:])
        cfg = ReplayConfiguration(replay_id=tag, workflow_id=template.workflow_id, authorized_target_origin=ORIGIN,
                                  secret_bindings={"password": password}, allow_local_sandbox=True)
        rep = await ReplayOrchestrator(artifact_store=store).execute_replay(
            workflow=template, config=cfg, secret_provider=InMemorySecretProvider({"password": password}),
            environment=env, bug_mode=bug_mode, persist_report=False)
        f = rep.observed_failure
        fp = f.fingerprint if f else None
        return ReplayOutcome(rep.reproduction_assessment, str(rep.execution.status.value if hasattr(rep.execution.status, "value") else rep.execution.status),
                             f.failure_category.value if f else None, f.http_status if f else None,
                             fp.failing_step_index if fp else None, fp.failing_path if fp else None,
                             fp.error_pattern if fp else None, fp.structural_hash if fp else None)
    finally:
        await env.stop()


async def reproduce(har_path: Path, workspace: Path, bug_mode: bool, runs: int = 3, store_dir: Optional[Path] = None) -> list[ReplayOutcome]:
    store_dir = store_dir or Path(tempfile.mkdtemp(prefix="wsreplay_"))
    store, template = await ingest_har(har_path, store_dir, "validation-har")
    return [await replay_once(store, template, workspace, bug_mode, f"val-{i}") for i in range(runs)]
