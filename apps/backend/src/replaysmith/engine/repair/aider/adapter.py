"""AiderAdapter: runs Aider on an isolated clone of a repo, pointed ONLY at the local budget proxy.

Isolation level achieved: ``weaker`` (host virtualenv process, minimal env, no keys/git creds, dead HTTP(S) proxy for
non-loopback traffic, kill-on-timeout). It is NOT a network sandbox: a process that ignores proxy env vars could still
open sockets. See docs/research/PROMPT27A_BUDGET_PROXY_AND_AIDER.md for why Docker isolation was not used.
"""

import asyncio
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from replaysmith.engine.budget.ledger import BudgetLedger
from replaysmith.engine.budget.redaction import SecretScrubber
from replaysmith.engine.repair.generator import PatchGenerator
from replaysmith.engine.repair.models import PatchCandidate, RepairConfiguration, RepairContext
from replaysmith.engine.validation.ground_truth import GroundTruthLeakError, assert_agent_workspace_clean

_SAFE_ENV_KEYS = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "WINDIR", "TEMP", "TMP", "LANG", "LC_ALL")
_DIFF_EXCLUDES = [":(exclude).aider*", ":(exclude)__pycache__", ":(exclude)*.pyc", ":(exclude).pytest_cache"]


class AiderRunConfig(BaseModel):
    aider_python: Path
    model: str = "test-model"  # name as known to the proxy; passed to Aider as openai/<model>
    edit_format: str = "diff"
    map_tokens: int = 0
    subprocess_timeout_seconds: float = 120.0
    aider_api_timeout_seconds: int = 60
    isolation: str = "weaker"
    command_override: Optional[List[str]] = None  # tests only (e.g. a hanging stub in place of Aider)
    extra_args: List[str] = Field(default_factory=list)


class AiderResult(BaseModel):
    plumbing_only: bool = True
    isolation: str = "weaker"
    patch: str = ""
    files_touched: List[str] = Field(default_factory=list)
    aider_version: str = ""
    exit_status: Optional[int] = None
    timed_out: bool = False
    aider_committed: bool = False
    stdout: str = ""
    stderr: str = ""
    proxy_usage: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None
    duration_seconds: float = 0.0


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass


def _git(cwd: Path, *args: str, check: bool = True) -> str:
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env={**{k: os.environ[k] for k in _SAFE_ENV_KEYS if k in os.environ},
                            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"})
    if check and p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {p.stderr.strip()[:300]}")
    return p.stdout


class AiderAdapter(PatchGenerator):
    """Implements the repository's PatchGenerator interface on top of an Aider subprocess."""

    def __init__(
        self,
        config: AiderRunConfig,
        proxy_url: str,
        proxy_token: str,
        ledger: Optional[BudgetLedger] = None,
        repository_path: Optional[Path] = None,
        scrubber: Optional[SecretScrubber] = None,
    ) -> None:
        if not proxy_url.startswith("http://127.0.0.1:"):
            raise ValueError("Aider may only be pointed at the local proxy on 127.0.0.1")
        self.config = config
        self.proxy_url = proxy_url.rstrip("/")
        self.proxy_token = proxy_token
        self.ledger = ledger
        self.repository_path = Path(repository_path) if repository_path else None
        self.scrubber = scrubber or SecretScrubber()
        self.scrubber.register(proxy_token)

    def is_configured(self) -> bool:
        return bool(self.config.command_override or Path(self.config.aider_python).exists())

    # -- environment ---------------------------------------------------------------------------
    def _build_env(self, home: Path) -> Dict[str, str]:
        env = {k: os.environ[k] for k in _SAFE_ENV_KEYS if k in os.environ}
        env.update(
            HOME=str(home), USERPROFILE=str(home), APPDATA=str(home), LOCALAPPDATA=str(home),
            OPENAI_API_KEY=self.proxy_token,  # per-run proxy token via env (not argv); never a provider key
            PYTHONIOENCODING="utf-8", PYTHONUTF8="1", LITELLM_LOCAL_MODEL_COST_MAP="True",
            HTTP_PROXY="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9", ALL_PROXY="http://127.0.0.1:9",
            NO_PROXY="127.0.0.1,localhost",
            GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="",
            SSH_ASKPASS="", AIDER_ANALYTICS="false",
        )
        return env

    def _aider_cmd(self, repo: Path, run_dir: Path, msg_file: Path, files: List[str]) -> List[str]:
        if self.config.command_override:
            return list(self.config.command_override)
        c = self.config
        cmd = [
            str(c.aider_python), "-m", "aider",
            "--model", f"openai/{c.model}", "--weak-model", f"openai/{c.model}",
            "--openai-api-base", f"{self.proxy_url}/v1",
            "--edit-format", c.edit_format, "--map-tokens", str(c.map_tokens),
            "--no-auto-commits", "--no-dirty-commits", "--no-auto-lint", "--no-stream", "--yes-always",
            "--no-analytics", "--no-check-update", "--no-show-release-notes", "--no-show-model-warnings",
            "--no-restore-chat-history", "--no-pretty", "--no-fancy-input", "--no-detect-urls", "--no-gitignore",
            "--no-attribute-author", "--no-attribute-committer",
            "--input-history-file", str(run_dir / "input.hist"), "--chat-history-file", str(run_dir / "chat.md"),
            "--llm-history-file", str(run_dir / "llm.log"),
            "--message-file", str(msg_file), "--timeout", str(c.aider_api_timeout_seconds),
        ]
        for f in files:
            cmd += ["--file", f]
        return cmd + list(c.extra_args)

    def _version(self, env: Dict[str, str]) -> str:
        if self.config.command_override:
            return "override"
        try:
            p = subprocess.run([str(self.config.aider_python), "-m", "aider", "--version"], capture_output=True, text=True,
                               timeout=60, env=env)
            return (p.stdout or p.stderr).strip().split()[-1]
        except Exception:
            return "unknown"

    # -- core ----------------------------------------------------------------------------------
    def run_sync(self, task_message: str, repo_path: Path, editable_files: List[str]) -> AiderResult:
        t0 = time.time()
        res = AiderResult(isolation=self.config.isolation)
        run_dir = Path(tempfile.mkdtemp(prefix="aider_run_"))
        clone = run_dir / "repo"
        home = run_dir / "home"
        home.mkdir()
        try:
            _git(run_dir, "clone", "-q", "--no-hardlinks", str(Path(repo_path).resolve()), str(clone))
            _git(clone, "remote", "remove", "origin", check=False)  # no remote left to reach
            assert_agent_workspace_clean(clone, allow_git=True)  # fail loudly if evaluator-only material is reachable
            head_before = _git(clone, "rev-parse", "HEAD").strip()
            msg_file = run_dir / "task.txt"
            msg_file.write_text(task_message, encoding="utf-8")
            env = self._build_env(home)
            res.aider_version = self._version(env)
            cmd = self._aider_cmd(clone, run_dir, msg_file, editable_files)
            popen_kw: Dict[str, Any] = {}
            if sys.platform != "win32":
                popen_kw["start_new_session"] = True
            started = time.time()
            proc = subprocess.Popen(cmd, cwd=clone, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                    encoding="utf-8", errors="replace", **popen_kw)
            try:
                out, err = proc.communicate(timeout=self.config.subprocess_timeout_seconds)
            except subprocess.TimeoutExpired:
                res.timed_out = True
                _kill_tree(proc)
                try:
                    out, err = proc.communicate(timeout=15)
                except Exception:
                    out, err = "", ""
                res.error = f"Aider subprocess exceeded {self.config.subprocess_timeout_seconds}s and was killed"
            res.exit_status = proc.returncode
            res.stdout, res.stderr = self.scrubber.scrub(out or "")[-6000:], self.scrubber.scrub(err or "")[-3000:]
            head_after = _git(clone, "rev-parse", "HEAD").strip()
            res.aider_committed = head_after != head_before
            _git(clone, "add", "-A", "--", ".", *_DIFF_EXCLUDES)
            res.patch = _git(clone, "diff", "--cached", "--no-color", "--binary")
            res.files_touched = [l for l in _git(clone, "diff", "--cached", "--name-only").splitlines() if l]
            res.proxy_usage = self._usage_since(started)
        except GroundTruthLeakError:
            raise
        except Exception as exc:
            res.error = self.scrubber.scrub(f"{type(exc).__name__}: {exc}")
        finally:
            res.duration_seconds = round(time.time() - t0, 3)
            shutil.rmtree(run_dir, ignore_errors=True)
        return res

    def _usage_since(self, started: float) -> Dict[str, Any]:
        if not self.ledger:
            return {}
        es = [e for e in self.ledger.read_entries() if e.get("ts", 0) >= started - 1]
        rec = [e for e in es if e.get("kind") == "reconcile"]
        return {
            "requests_reconciled": len(rec),
            "requests_denied": sum(1 for e in es if e.get("kind") == "deny"),
            "input_tokens": sum(e.get("input_tokens", 0) for e in rec),
            "output_tokens": sum(e.get("output_tokens", 0) for e in rec),
            "cost_inr": round(sum(e.get("cost_inr", 0.0) for e in rec), 6),
            "outcomes": sorted({e.get("outcome", "") for e in es if e.get("kind") != "reserve"}),
            "plumbing_only": all(e.get("plumbing_only", False) for e in es) if es else True,
        }

    async def run(self, task_message: str, repo_path: Path, editable_files: List[str]) -> AiderResult:
        return await asyncio.to_thread(self.run_sync, task_message, repo_path, editable_files)

    # -- PatchGenerator interface --------------------------------------------------------------
    async def generate_candidates(self, context: RepairContext, config: RepairConfiguration) -> List[PatchCandidate]:
        if self.repository_path is None:
            raise ValueError("AiderAdapter.repository_path is required for generate_candidates")
        msg = (
            f"Fix the failing behaviour ({context.failure_category}, fingerprint {context.failure_fingerprint}). "
            f"The regression test is {context.synthesized_test_path}. Make the smallest change in non-test source files."
        )
        files = [p for p in context.model_dump().get("editable_files", [])] if hasattr(context, "editable_files") else []
        res = await self.run(msg, self.repository_path, files)
        if not res.patch.strip():
            return []
        return [
            PatchCandidate(
                repair_id=context.repair_id, candidate_description="Aider-generated patch (plumbing only)",
                unified_diff=res.patch, files_changed=res.files_touched, generation_provider="aider",
                model_metadata={"aider_version": res.aider_version, "plumbing_only": res.plumbing_only,
                                "isolation": res.isolation, "proxy_usage": res.proxy_usage},
            )
        ]
