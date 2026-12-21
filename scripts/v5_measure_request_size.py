"""MEASURE the real request size of every v5 (bug, arm): real AiderAdapter + real budget proxy + MOCK upstream. No key, no network, no model.

For each bug (HB-001..004) and arm (C0, C0R, C1) it builds the v5 workspace exactly like the orchestrator (leak-scanned, one commit), runs the pinned
Aider (edit format and map_tokens read from the v4 freeze, which v5 reuses) through the proxy, and records what the proxy and the mock upstream saw:
the proxy-side input-token ESTIMATE (the number the reservation uses), the character and estimated-token counts per message (system / examples / files /
task), and the number and token total of the files given to Aider. Records are tagged plumbing_only=true.

    python scripts/v5_measure_request_size.py [--out storage/research/v5/request_size_measurement.json]
"""
from __future__ import annotations

import argparse
import json
import secrets
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "backend" / "src"))

from replaysmith.engine.budget import BudgetLedger, BudgetManager                                  # noqa: E402
from replaysmith.engine.budget.mock_upstream import MockUpstream                                   # noqa: E402
from replaysmith.engine.budget.proxy import ProxyConfig, create_proxy_app                          # noqa: E402
from replaysmith.engine.budget.serving import ThreadedServer                                       # noqa: E402
from replaysmith.engine.budget.tokens import estimate_tokens                                       # noqa: E402
from replaysmith.engine.budget.upstreams import mock_upstream                                      # noqa: E402
from replaysmith.engine.experiment.config import FrozenConfig                                      # noqa: E402
from replaysmith.engine.experiment.policy import POLICY                                            # noqa: E402
from replaysmith.engine.experiment.rehearsal import MODEL, synthetic_budget                        # noqa: E402
from replaysmith.engine.repair.aider import AiderAdapter, AiderRunConfig                           # noqa: E402
from replaysmith.engine.validation.v5_registry import EDITABLE_FILES, V5_BUGS                      # noqa: E402
from replaysmith.engine.validation.v5_workspace import build_v5_workspace                          # noqa: E402

SPEC_DIR = ROOT / "storage/research/v5/pipeline/specs"
CHAT = "I reviewed the code and have nothing further to change."


def classify(messages: list, files: list, task: str) -> dict:
    """Split the request into: system prompt, files context, task message, everything else (examples / framing). Character counts and bytes/3 token estimates."""
    out = {"system": 0, "files": 0, "task": 0, "other": 0}
    counts = {"system": 0, "files": 0, "task": 0, "other": 0}
    for m in messages:
        c = m.get("content")
        text = c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
        if m.get("role") == "system":
            k = "system"
        elif task[:80] in text:
            k = "task"
        elif any(Path(f).name in text for f in files) and len(text) > 800:
            k = "files"
        else:
            k = "other"
        out[k] += len(text)
        counts[k] += estimate_tokens(text)
    return {"chars": out, "est_tokens": counts}


def main() -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default=str(ROOT / "storage/research/v5/request_size_measurement.json")); a = ap.parse_args()
    frozen = FrozenConfig.load(root=ROOT)                      # v4 freeze: v5 reuses the same Aider flags, edit format and map_tokens
    aider_py = ROOT / "storage/tools/aider-venv/Scripts/python.exe"
    results = []
    for bug in sorted(V5_BUGS):
        files = list(EDITABLE_FILES[bug])
        file_tokens = {f: estimate_tokens((ROOT / "demo-shop-l" / f).read_text(encoding="utf-8")) for f in files}
        for arm in ("C0", "C0R", "C1"):
            tmp = Path(tempfile.mkdtemp(prefix="measure_"))
            try:
                ws = build_v5_workspace(tmp / "ws", ROOT, bug_patch=ROOT / V5_BUGS[bug].inject_patch, bug_id=bug, init_git=True)
                task = (SPEC_DIR / bug / f"{arm}.txt").read_text(encoding="utf-8")
                up = MockUpstream([{"content": CHAT, "usage": {"prompt_tokens": 1, "completion_tokens": 1}}]).start()
                ledger = BudgetLedger(tmp / "ledger")
                manager = BudgetManager(ledger, synthetic_budget(200.0), plumbing_only=True)
                token = secrets.token_urlsafe(24)
                pol = POLICY["proxy"]
                app = create_proxy_app(manager, mock_upstream(up.url), ProxyConfig(token=token, max_tokens_ceiling=pol["max_tokens_ceiling"], max_requests=1,
                                       request_deadline_seconds=float(pol["request_deadline_s"]), purpose="smoke", plumbing_only=True,
                                       max_consecutive_failures=pol["max_consecutive_failures"]))
                srv = ThreadedServer(app).start()
                run = AiderRunConfig(aider_python=aider_py, model=MODEL, edit_format=frozen.edit_format, map_tokens=frozen.map_tokens, max_requests=1,
                                     subprocess_timeout_seconds=frozen.iteration_timeout_s)
                t0 = time.time()
                res = AiderAdapter(run, proxy_url=srv.url, proxy_token=token, ledger=ledger).run_sync(task, ws, files)
                seen = up.requests[0]["body"] if up.requests else None
                reserve = next((e for e in ledger.read_entries() if e.get("kind") == "reserve"), {})
                rec = {"bug": bug, "arm": arm, "plumbing_only": True, "aider_version": res.aider_version, "aider_error": res.error, "aider_exit": res.exit_status,
                       "mock_requests_received": len(up.requests), "wall_seconds": round(time.time() - t0, 1),
                       "files_given": {"count": len(files), "est_tokens_total": sum(file_tokens.values()), "est_tokens_by_file": file_tokens},
                       "task_message": {"chars": len(task), "est_tokens": estimate_tokens(task)}}
                if seen:
                    msgs = seen["messages"]
                    rec["proxy_input_token_estimate"] = reserve.get("input_tokens")
                    rec["request"] = {"n_messages": len(msgs), "total_chars": sum(len(m["content"]) if isinstance(m.get("content"), str) else len(json.dumps(m.get("content"))) for m in msgs),
                                      "max_tokens_sent": seen.get("max_tokens"), "split": classify(msgs, files, task)}
                results.append(rec)
                print(bug, arm, "proxy_est_in=", rec.get("proxy_input_token_estimate"), "files=", rec["files_given"]["est_tokens_total"], "task=", rec["task_message"]["est_tokens"],
                      "err=", res.error, flush=True)
                srv.stop(); up.stop()
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
    Path(a.out).write_text(json.dumps({"plumbing_only": True, "note": "real Aider + real proxy + MOCK upstream; no key, no network; sizes are what the proxy would see",
                                       "records": results}, indent=1), encoding="utf-8")
    print("wrote", a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
