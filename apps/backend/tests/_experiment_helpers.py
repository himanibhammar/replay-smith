"""Shared helpers for experiment tests: scripted agent/checker/scorer, synthetic budget (TEST-ONLY prices), patch builder."""
import difflib
from pathlib import Path

from replaysmith.engine.budget import BudgetConfig, BudgetLedger, BudgetManager, FxRate, ModelPrice
from replaysmith.engine.budget.mock_upstream import MockUpstream
from replaysmith.engine.budget.upstreams import mock_upstream
from replaysmith.engine.experiment.checks import PASS, StageOutcome
from replaysmith.engine.experiment.config import FrozenConfig
from replaysmith.engine.experiment.orchestrator import OrchestratorDeps
from replaysmith.engine.repair.aider.adapter import AiderResult
from replaysmith.engine.validation.ground_truth import repo_root_from

ROOT = repo_root_from()
SPEC_DIR = ROOT / "storage/benchmarks/ablation_specs_27d"
MODEL = "mock-model"


def synthetic_cfg(cap=200.0) -> BudgetConfig:
    return BudgetConfig(project_cap_inr=cap, allocations_inr={"ablation": 10_000.0, "ablation_secondary": 10_000.0, "smoke": 10.0},
                        prices={MODEL: ModelPrice(input_usd_per_mtok=1.0, output_usd_per_mtok=4.0, price_source_url="TEST-ONLY", verified_on="2000-01-01", status="VERIFIED")},
                        fx=FxRate(usd_to_inr=100.0, source_url="TEST-ONLY", verified_on="2000-01-01", status="VERIFIED"))


def make_patch(ws: Path, rel: str, old: str, new: str) -> str:
    with open(ws / rel, encoding="utf-8", newline="") as fh:           # keep CRLF/LF exactly as the file has it
        text = fh.read()
    assert old in text, (rel, old)
    a, b = text.splitlines(keepends=True), text.replace(old, new, 1).splitlines(keepends=True)
    return "".join(difflib.unified_diff(a, b, f"a/{rel}", f"b/{rel}"))


def ok_stages():
    return [StageOutcome(n, PASS, "ok", 0.1, "host") for n in ("patch_inspection", "static_checks", "visible_test", "demoshop_suite", "failure_reproduction", "final_tree_secret_scan")]


def fail_stage(name="visible_test", tail="E   AssertionError: assert 400 == 200"):
    s = ok_stages()
    for x in s:
        if x.name == name:
            x.verdict, x.detail, x.tail = "FAIL", "0 passed / 1 failed / 0 errors", tail
    return s


class Script:
    """Scripted behaviours: agent(i) -> AiderResult kwargs or callable(ws)->kwargs; checker(i) -> stages; scorer -> dict."""
    def __init__(self, agent, checks=None, score=None):
        self.agent, self.checks, self.score = list(agent), list(checks or []), score
        self.agent_calls, self.check_calls, self.messages, self.score_calls = 0, 0, [], 0

    def agent_factory(self, proxy_url, token, timeout):
        def run(msg, ws, files):
            self.messages.append(msg)
            b = self.agent[min(self.agent_calls, len(self.agent) - 1)]
            self.agent_calls += 1
            kw = b(ws) if callable(b) else dict(b)
            return AiderResult(plumbing_only=True, **kw)
        return run

    def checker_factory(self, bug):
        outer = self

        class C:
            async def run(self, ws, diff):
                s = outer.checks[min(outer.check_calls, len(outer.checks) - 1)]
                outer.check_calls += 1
                return s

            def close(self): pass
        return C()

    def scorer_factory(self, bug):
        async def score(diff, label):
            self.score_calls += 1
            return self.score
        return score


def accepted_score():
    return {"accepted": True, "rejected_at": None, "overfit_suspected": False, "total_s": 1.0,
            "stages": [{"name": n, "verdict": "PASS"} for n in ("patch_inspection", "static_checks", "visible_test", "demoshop_suite", "failure_reproduction", "heldout_suite", "final_tree_secret_scan")]}


def overfit_score():
    d = accepted_score(); d["accepted"], d["rejected_at"], d["overfit_suspected"] = False, "heldout_suite", True
    for s in d["stages"]:
        if s["name"] == "heldout_suite":
            s["verdict"] = "FAIL"
    return d


def make_deps(script: Script, tmp: Path, cap=200.0, upstream=None, frozen=None, evidence=None, study="primary", **kw) -> OrchestratorDeps:
    ledger = BudgetLedger(tmp / "ledger")
    return OrchestratorDeps(frozen=frozen or FrozenConfig.load(study=study), root=ROOT, spec_dir=SPEC_DIR, manager=BudgetManager(ledger, synthetic_cfg(cap), plumbing_only=True),
                            ledger=ledger, upstream=upstream or mock_upstream("http://127.0.0.1:9"), model_id=MODEL, plumbing_only=True,
                            evidence_flags=evidence or {}, agent_factory=script.agent_factory, checker_factory=script.checker_factory,
                            scorer_factory=script.scorer_factory, **kw)
