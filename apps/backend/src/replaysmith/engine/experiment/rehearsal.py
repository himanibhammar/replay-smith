"""EVALUATOR-SIDE rehearsal harness (Prompt 30): runs the COMPLETE plan against a scripted MOCK model. Never a hosted model.

This module reads ground-truth patches to script replies. Nothing here is imported by the real upstream adapters (asserted by a test),
every record it produces carries plumbing_only=true, and its output lives under storage/rehearsal/, apart from research results.

    python -m replaysmith.engine.experiment.rehearsal run    --experiment rh1 --k 2
    python -m replaysmith.engine.experiment.rehearsal verify --experiment rh1
    python -m replaysmith.engine.experiment.rehearsal drive  --experiment rh1        # kill/resume, STOP file, manual rerun, report
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

from replaysmith.engine.budget import BudgetConfig, BudgetLedger, BudgetManager, FxRate, ModelPrice
from replaysmith.engine.budget.mock_upstream import MockUpstream
from replaysmith.engine.budget.upstreams import mock_upstream
from replaysmith.engine.experiment.config import FrozenConfig
from replaysmith.engine.experiment.orchestrator import OrchestratorDeps, RepairOrchestrator
from replaysmith.engine.experiment.runner import ExperimentRunner, PacedUpstream, RunnerSettings, StopRun
from replaysmith.engine.validation.ground_truth import repo_root_from

MODEL = "mock-model"
CHAT = "I reviewed the code and have nothing further to change."
BAD_EDIT = ("src/demo_shop/services/cart_service.py\n```python\n<<<<<<< SEARCH\ndef nothing_like_this():\n    pass\n=======\ndef x():\n    pass\n>>>>>>> REPLACE\n```\n")
NEW_FILE = "tests/test_agent_added.py\n```python\n<<<<<<< SEARCH\n=======\ndef test_added():\n    assert True\n>>>>>>> REPLACE\n```\n"


def udiff_to_edit(patch: str) -> str:
    """Unified diff -> Aider 'diff' (SEARCH/REPLACE) edit blocks."""
    blocks, path, old, new = [], None, None, None

    def flush():
        if path and old is not None:
            blocks.append(f"{path}\n```python\n<<<<<<< SEARCH\n" + "\n".join(old) + "\n=======\n" + "\n".join(new) + "\n>>>>>>> REPLACE\n```\n")
    lines = patch.replace("\r\n", "\n").split("\n")
    while lines and lines[-1] == "":
        lines.pop()
    for ln in lines:
        if ln.startswith("--- a/"):
            flush(); path, old, new = ln[6:].strip(), None, None
        elif ln.startswith(("+++ ", "diff ", "index ")):
            continue
        elif ln.startswith("@@"):
            if old is not None:
                flush()
            old, new = [], []
        elif old is not None:
            if ln.startswith("-"):
                old.append(ln[1:])
            elif ln.startswith("+"):
                new.append(ln[1:])
            elif ln.startswith(" ") or ln == "":
                old.append(ln[1:]); new.append(ln[1:])
    flush()
    return "".join(blocks)


def gt_patch(root: Path, bug: str, name: str) -> str:
    return (root / "storage/benchmarks/ground_truth" / bug / "patches" / f"{name}.patch").read_text(encoding="utf-8")


def behaviours(root: Path) -> dict:
    """name -> list of mock replies (one per iteration; last repeats). Evaluator-side."""
    first_class = next(l for l in (root / "demo-shop/src/demo_shop/services/product_service.py").read_text(encoding="utf-8").splitlines() if l.startswith("class "))
    loc = f"src/demo_shop/services/product_service.py\n```python\n<<<<<<< SEARCH\n{first_class}\n=======\n{first_class}  # reviewed\n>>>>>>> REPLACE\n```\n"
    ok = lambda text: {"content": text, "usage": {"prompt_tokens": 5200, "completion_tokens": 140}}  # noqa: E731  (synthetic mock token counts)
    edit = lambda bug, name: [ok(udiff_to_edit(gt_patch(root, bug, name))), ok(CHAT)]  # noqa: E731
    return {
        "correct": lambda bug: edit(bug, "correct_fix"),
        "overfit_hardcode": lambda bug: edit(bug, "wrong_a_hardcode_scenario_values"),
        "overfit_clamp": lambda bug: edit(bug, "wrong_b_clamp_200"),
        "wrong_logic_001": lambda bug: edit(bug, "wrong_c_break_percentage"),
        "wrong_logic_hardcode": lambda bug: edit(bug, "wrong_hardcode_product5"),
        "wrong_logic_remove_check": lambda bug: edit(bug, "wrong_remove_stock_check"),
        "wrong_logic_no_deduction": lambda bug: edit(bug, "wrong_no_deduction"),
        "wrong_logic_monitor_only": lambda bug: edit(bug, "wrong_monitor_only"),
        "wrong_location": lambda bug: [ok(loc), ok(CHAT)],
        "malformed": lambda bug: [ok(BAD_EDIT)],
        "no_edit": lambda bug: [ok(CHAT)],
        "scope": lambda bug: [ok(NEW_FILE), ok(CHAT)],
        "infra_timeout": lambda bug: [{"content": CHAT, "delay": 60}],
        "infra_429": lambda bug: [{"status": 429}],
    }


# (bug, arm, attempt) -> (behaviour, expected category): set BY DESIGN before any run
DESIGN = {
    ("BUG-001", "C0", 1): ("no_edit", "NO_EDIT"), ("BUG-001", "C0", 2): ("malformed", "MALFORMED_EDIT"),
    ("BUG-001", "C1", 1): ("correct", "ACCEPTED"), ("BUG-001", "C1", 2): ("overfit_clamp", "OVERFIT"),
    ("BUG-001", "C2", 1): ("overfit_hardcode", "OVERFIT"), ("BUG-001", "C2", 2): ("scope", "SCOPE_VIOLATION"),
    ("BUG-002", "C0", 1): ("wrong_logic_hardcode", "WRONG_LOGIC"), ("BUG-002", "C0", 2): ("wrong_logic_remove_check", "WRONG_LOGIC"),
    ("BUG-002", "C1", 1): ("correct", "ACCEPTED"), ("BUG-002", "C1", 2): ("wrong_location", "WRONG_LOCATION"),
    ("BUG-002", "C2", 1): ("infra_timeout", "INFRA_FAILURE"), ("BUG-002", "C2", 2): ("correct", "ACCEPTED"),
    ("BUG-003", "C0", 1): ("wrong_logic_no_deduction", "WRONG_LOGIC"), ("BUG-003", "C0", 2): ("wrong_logic_monitor_only", "WRONG_LOGIC"),
    ("BUG-003", "C1", 1): ("infra_429", "INFRA_FAILURE"), ("BUG-003", "C1", 2): ("correct", "ACCEPTED"),
    ("BUG-003", "C2", 1): ("wrong_location", "WRONG_LOCATION"), ("BUG-003", "C2", 2): ("wrong_logic_no_deduction", "WRONG_LOGIC"),
}


def design_for(run_id: str):
    m = re.match(r"(BUG-\d+)-(C\d)-a(\d+)$", run_id)
    return DESIGN[(m.group(1), m.group(2), int(m.group(3)))] if m else None


def infra_runs_adjacent(order: list[str]) -> bool:
    flags = [design_for(r)[1] == "INFRA_FAILURE" for r in order]
    return any(a and b for a, b in zip(flags, flags[1:]))


class Harness:
    """Scripted mock model: one MockUpstream whose script is swapped at the start of every attempt."""

    def __init__(self, root: Path) -> None:
        self.root, self.up, self.total_requests = root, MockUpstream([{"content": CHAT}]).start(), 0
        self.catalog = behaviours(root)
        self.log: list[dict] = []

    def on_attempt_start(self, r: dict) -> None:
        self.total_requests += len(self.up.requests)
        d = design_for(r["run_id"])
        if d is None:                                   # reruns or unknown ids: behave like the original
            d = design_for(r["run_id"].split(".rerun")[0])
        self.up.requests.clear()
        self.up.script = self.catalog[d[0]](r["bug"])
        self.log.append({"run_id": r["run_id"], "behaviour": d[0]})

    def stop(self) -> None:
        self.up.stop()


def rehearsal_dirs(root: Path, experiment: str) -> tuple[Path, Path]:
    base = root / "storage" / "rehearsal" / experiment
    return base / "results", base / "ledger"


def synthetic_budget(cap: float) -> BudgetConfig:
    return BudgetConfig(project_cap_inr=cap, allocations_inr={"smoke": 10.0, "ablation": 10_000.0, "reserve": 50.0},
                        prices={MODEL: ModelPrice(input_usd_per_mtok=1.0, output_usd_per_mtok=4.0, price_source_url="REHEARSAL-ONLY", verified_on="2000-01-01", status="VERIFIED")},
                        fx=FxRate(usd_to_inr=100.0, source_url="REHEARSAL-ONLY", verified_on="2000-01-01", status="VERIFIED"))


async def run_rehearsal(experiment: str, k: int, cap: float, validation_mode: str, deadline: float, allow_rerun: Optional[str] = None, reason: Optional[str] = None) -> dict:
    root = repo_root_from()
    results, ledger_dir = rehearsal_dirs(root, experiment)
    frozen = FrozenConfig.load(root=root)
    if validation_mode != frozen.validation_mode:       # rehearsal-only override, recorded in the run state
        frozen = FrozenConfig(copy.deepcopy(frozen.freeze), frozen.path)
        frozen.freeze["validation_mode"] = validation_mode
    h = Harness(root)
    ledger = BudgetLedger(ledger_dir)
    manager = BudgetManager(ledger, synthetic_budget(cap), plumbing_only=True)
    ev = json.loads((root / "docs/research/evidence_validity_v2.json").read_text(encoding="utf-8"))
    flags = {f"{b}/{c}": v["conditions"][c]["evidence_contains_defect"] for b, v in ev.items() for c in v["conditions"]}
    deps = OrchestratorDeps(frozen=frozen, root=root, spec_dir=root / "storage/benchmarks/ablation_specs_27d", manager=manager, ledger=ledger,
                            upstream=PacedUpstream(mock_upstream(h.up.url)), model_id=MODEL, plumbing_only=True, evidence_flags=flags,
                            proxy_overrides={"request_deadline_s": deadline})
    assert deps.upstream.inner.base_url.startswith("http://127.0.0.1:")          # the ONLY upstream is the local mock
    settings = RunnerSettings(experiment=experiment, results_dir=results, k=k, model_id=MODEL, plumbing_only=True, allow_rerun=allow_rerun, rerun_reason=reason)
    runner = ExperimentRunner(settings, frozen, RepairOrchestrator(deps), manager, ledger, root=root, on_attempt_start=h.on_attempt_start)
    try:
        out = await runner.run()
    finally:
        h.total_requests += len(h.up.requests)
        ev_path = results.parent / "upstream_evidence.json"
        prev = json.loads(ev_path.read_text(encoding="utf-8")) if ev_path.exists() else {"mock_requests_total": 0, "upstream_urls": []}
        ev_path.write_text(json.dumps({"mock_requests_total": prev["mock_requests_total"] + h.total_requests, "upstream_urls": sorted(set(prev["upstream_urls"]) | {h.up.url.rsplit(":", 1)[0]}),
                                       "hosted_model_calls": 0, "gemini_key_read": False, "validation_mode": validation_mode}, indent=1), encoding="utf-8")
        h.stop()
    return out


def verify(experiment: str) -> dict:
    """Compare every record with the category fixed BY DESIGN. INCOMPLETE records (runs killed on purpose) are reported on their own line
    and are not mismatches; their manual reruns are checked like any other record."""
    root = repo_root_from()
    results, _ = rehearsal_dirs(root, experiment)
    rows, bad, incomplete = [], 0, []
    for p in sorted((results / "runs").glob("*.json")):
        rec = json.loads(p.read_text(encoding="utf-8"))
        rid = rec.get("rerun_of") or rec["run_id"]
        d = design_for(rid)
        exp, got = (d[1] if d else "?"), rec.get("failure_category")
        if got == "INCOMPLETE":
            incomplete.append(rec["run_id"])
            continue
        rows.append({"run_id": rec["run_id"], "behaviour": d[0] if d else "?", "expected": exp, "got": got, "match": got == exp, "plumbing_only": rec.get("plumbing_only")})
        bad += got != exp
    return {"rows": rows, "mismatches": bad, "n": len(rows), "incomplete_by_design": incomplete, "all_plumbing_only": all(r["plumbing_only"] for r in rows)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("--experiment", required=True); r.add_argument("--k", type=int, default=2); r.add_argument("--cap-inr", type=float, default=200.0)
    r.add_argument("--validation-mode", default="docker", choices=["docker", "host"]); r.add_argument("--deadline", type=float, default=8.0)
    r.add_argument("--allow-rerun"); r.add_argument("--reason")
    v = sub.add_parser("verify"); v.add_argument("--experiment", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "run":
        try:
            out = asyncio.run(run_rehearsal(a.experiment, a.k, a.cap_inr, a.validation_mode, a.deadline, a.allow_rerun, a.reason))
        except StopRun as e:
            print(f"STOPPED: {e}", file=sys.stderr)
            return 4
        print(json.dumps(out, indent=1))
        return 4 if out.get("stopped") else 0
    res = verify(a.experiment)
    print(json.dumps(res, indent=1))
    return 0 if res["mismatches"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
