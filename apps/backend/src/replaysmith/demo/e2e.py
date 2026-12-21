"""Chained demo runner: failure (HAR) -> replay -> minimize -> analysis -> evidence -> repair -> validation -> PR package -> awaiting human approval.

    python -m replaysmith.demo.e2e run    --scenario hb002 --repair {mock|stored|real} [--analysis {stored,live}] --out <run_dir> [--stop-after <stage>]
    python -m replaysmith.demo.e2e resume --out <run_dir>
    python -m replaysmith.demo.e2e status --out <run_dir>

Additive: it calls existing public functions only (workspace builder, HAR report, replay, spec builder, orchestrator, validation engine); no sealed file is edited.
Sequential, resumable at stage level, idempotent. Every stage appends one line to ``events.jsonl`` with its data-source label (LIVE / STORED / FIXTURE / MOCK).
Nothing here pushes, merges or contacts GitHub. ``--repair real`` is refused without ``--i-have-approval`` AND a passing budget preflight, makes exactly one
request (no retries) with the 8,192 output ceiling (a demo setting, not a research result) and classifies an output that reaches the ceiling as CAP_HIT."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from datetime import date
from pathlib import Path
from typing import Callable, Optional

from replaysmith.demo import bundle as B
from replaysmith.demo.events import EventLog, now
from replaysmith.demo.scenarios import SCENARIOS, Scenario

STAGES = ["setup", "har", "detect", "replay", "minimize", "analysis", "evidence", "repair", "validate", "pr_package", "final"]
DEMO_PURPOSE = "demo"
DEMO_EXPERIMENT = "demo-golden"
DEMO_CAP_INR = 40.0
DEMO_MAX_REQUESTS = 6
DEMO_CEILING = 8192                  # demo setting (not a research result): the hidden-thinking share of the 4,096 pilot-1 ceiling hid the answer in 6 of 16 attempts
THINKING_RESERVE = 1024
WORST_CASE_INPUT = 16000
CAP_MARGIN = 8                       # the provider reports (ceiling - 4) billed output at the cap; pilot-1 evidence
EXIT = {"ok": 0, "usage": 2, "stage_failed": 3, "leak": 4, "not_accepted": 5, "cap_hit": 6, "stopped": 0}
COST_LABEL = "locally computed, not Google-verified"
PIPELINE_REL = Path("storage") / "research" / "v5" / "pipeline"
NO_GT_NOTE = "counts, hashes and labels only; no evaluator-side text, no ground-truth text, no key"


class RunFailed(Exception):
    def __init__(self, msg: str, code: str = "stage_failed") -> None:
        super().__init__(msg)
        self.code = code


def repo_root() -> Path:
    from replaysmith.engine.validation.ground_truth import repo_root_from
    return repo_root_from()


def sha256_file(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _ref(root: Path, p: Path) -> dict:
    p = Path(p)
    return {"path": p.relative_to(root).as_posix() if p.is_absolute() and root in p.parents else p.name, "sha256_short": sha256_file(p)[:12] if p.is_file() else None}


# ---------------------------------------------------------------------------------------------------------------- real-repair guard
def worst_case_inr(cfg, model: str, ceiling: int = DEMO_CEILING, est_input: int = WORST_CASE_INPUT, thinking_reserve: int = THINKING_RESERVE) -> float:
    """The unified worst-case reservation: (est_input x input price + (ceiling + thinking reserve) x output price) x FX. Locally computed."""
    pr = cfg.price_for(model)
    return round((est_input * pr.input_usd_per_mtok + (ceiling + thinking_reserve) * pr.output_usd_per_mtok) / 1e6 * cfg.fx.usd_to_inr, 6)


KEY_VAR = "GEMINI_API_KEY"


def key_present() -> bool:
    """True when the key variable has a value in this process or in the user's Windows environment. Returns a boolean only: the value is never returned or stored."""
    if os.environ.get(KEY_VAR):
        return True
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return bool(winreg.QueryValueEx(k, KEY_VAR)[0])
    except (ImportError, OSError):
        return False


def _load_key_for_this_process() -> None:
    """Runner process only (never the UI API): make the user-level variable visible to the budget-proxy path of THIS process, exactly as the v5 pilot did from a terminal."""
    if os.environ.get(KEY_VAR):
        return
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            v = winreg.QueryValueEx(k, KEY_VAR)[0]
        if v:
            os.environ[KEY_VAR] = v
    except (ImportError, OSError):
        pass


def docker_up() -> bool:
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0
    except Exception:  # noqa: BLE001
        return False


def real_repair_guard(*, approved: bool, key_present: bool, remaining_inr: float, per_request_inr: float, demo_spent_inr: float, demo_requests: int,
                      docker_ok: bool, price_valid_until: Optional[str], today: date, demo_cap_inr: float = DEMO_CAP_INR, max_requests: int = DEMO_MAX_REQUESTS) -> list:
    """Reasons a real (paid) repair must NOT start. Empty list = every precondition holds. Pure: no I/O, so it is unit-tested."""
    r = []
    if not approved:
        r.append("--i-have-approval was not passed (every paid request needs the owner's typed 'approved' in chat first)")
    if not key_present:
        r.append("GEMINI_API_KEY is not present in this process (it is only ever read by the budget proxy path; launch the run from a terminal that loads it for this one process)")
    if per_request_inr > remaining_inr + 1e-9:
        r.append(f"the worst-case reservation INR {per_request_inr:.4f} does not fit the remaining budget INR {remaining_inr:.4f}")
    if demo_spent_inr + per_request_inr > demo_cap_inr + 1e-9:
        r.append(f"demo cap: INR {demo_spent_inr:.2f} spent + worst case INR {per_request_inr:.4f} would exceed INR {demo_cap_inr:.2f}")
    if demo_requests >= max_requests:
        r.append(f"demo request limit reached ({demo_requests} of {max_requests})")
    if not docker_ok:
        r.append("Docker is not running (validation runs in Docker)")
    if price_valid_until and today > date.fromisoformat(price_valid_until):
        r.append(f"the price entry expired on {price_valid_until}")
    return r


# ------------------------------------------------------------------------------------------------------------------------ run object
class Run:
    def __init__(self, out: Path, scenario: Optional[Scenario] = None, repair: Optional[str] = None, analysis: str = "stored", approved: bool = False,
                 validation_mode: str = "docker", on_stage: Optional[Callable] = None, offline: bool = False) -> None:
        self.out = Path(out)
        self.root = repo_root()
        self.mf_path = self.out / "manifest.json"
        self.out.mkdir(parents=True, exist_ok=True)
        if self.mf_path.is_file():
            self.mf = json.loads(self.mf_path.read_text(encoding="utf-8"))
            sc = self.mf["scenario"]
            self.sc = SCENARIOS[sc]
            self.repair, self.analysis = self.mf["repair"], self.mf["analysis"]
            self.validation_mode = self.mf.get("validation_mode", validation_mode)
            self.offline = bool(self.mf.get("offline"))
        else:
            if scenario is None or repair is None:
                raise RunFailed("a new run needs --scenario and --repair", "usage")
            if offline and (repair != "stored" or analysis != "stored"):
                raise RunFailed("--offline needs --repair stored and --analysis stored (it replays files only)", "usage")
            self.offline = offline
            self.sc, self.repair, self.analysis, self.validation_mode = scenario, repair, analysis, validation_mode
            self.mf = {"run_id": self._run_id(), "scenario": scenario.id, "bug": scenario.bug, "repair": repair, "analysis": analysis, "validation_mode": validation_mode, "offline": offline,
                       "created_at": now(), "stages": {}, "final_state": None, "note": NO_GT_NOTE}
        self.approved = approved
        self.events = EventLog(self.out, self.mf["run_id"])
        self.on_stage = on_stage
        (self.out / "state").mkdir(exist_ok=True)

    def _run_id(self) -> str:
        return "DEMO-" + re.sub(r"[^A-Za-z0-9]", "", self.out.name.upper())[:20] or "DEMO-RUN"

    # ---- persistence
    def save(self) -> None:
        tmp = self.mf_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.mf, indent=1), encoding="utf-8")
        os.replace(tmp, self.mf_path)

    def put(self, name: str, obj: dict) -> None:
        (self.out / "state" / f"{name}.json").write_text(json.dumps(obj, indent=1, default=str), encoding="utf-8")

    def get(self, name: str) -> dict:
        p = self.out / "state" / f"{name}.json"
        if not p.is_file():
            raise RunFailed(f"missing state of stage '{name}' (run the earlier stages first)")
        return json.loads(p.read_text(encoding="utf-8"))

    def stage_done(self, name: str) -> bool:
        s = self.mf["stages"].get(name)
        if not s or s.get("status") != "completed":
            return False
        for rel, h in (s.get("artifacts") or {}).items():            # an edited or missing artifact invalidates the stage (idempotent resume)
            p = self.out / rel
            if not p.is_file() or sha256_file(p) != h:
                return False
        return True

    def artifacts(self, rels: list) -> dict:
        return {r: sha256_file(self.out / r) for r in rels if (self.out / r).is_file()}

    # ---- the chain
    def execute(self, stop_after: Optional[str] = None) -> int:
        if stop_after and stop_after not in STAGES:
            raise RunFailed(f"unknown stage '{stop_after}' (stages: {', '.join(STAGES)})", "usage")
        if self.repair == "real" and not self.stage_done("repair"):
            reasons = self.real_reasons()[0]              # refuse BEFORE any stage runs or any event is written
            if reasons:
                raise RunFailed("real repair refused: " + " | ".join(reasons), "usage")
        if self.mf["final_state"] is None and not any(self.mf["stages"].values()):
            self.events.emit("run_created", None, {"scenario": self.sc.id, "bug": self.sc.bug, "repair": self.repair, "analysis": self.analysis,
                                                     "note": self.sc.note}, "live")
        self.events.emit("run_started", None, {"stages": STAGES, "stop_after": stop_after}, "live")
        forced = False                                    # once a stage has re-run, every later stage re-runs too (its inputs may have changed)
        for name in STAGES:
            if self.stage_done(name) and not forced:
                self.events.emit("stage_status", name, {"status": "skipped_already_completed"}, self.mf["stages"][name].get("source", "none"))
            else:
                forced = True
                code = self._run_stage(name)
                if code is not None:
                    return code
            if stop_after == name:
                self.events.emit("log", name, {"message": f"stopped after stage '{name}' as requested"}, "live")
                return EXIT["stopped"]
        return self._finish()

    def _run_stage(self, name: str) -> Optional[int]:
        fn = getattr(self, "stage_" + name)
        t0 = time.monotonic()
        self.mf["stages"][name] = {"status": "running", "started_at": now()}
        self.save()
        self.events.emit("stage_started", name, {}, "live")
        try:
            source, summary, rels = fn()
        except RunFailed as e:
            return self._fail(name, str(e), e.code, t0)
        except Exception as e:  # noqa: BLE001
            return self._fail(name, f"{type(e).__name__}: {str(e)[:300]}", "stage_failed", t0, traceback.format_exc()[-700:])
        secs = round(time.monotonic() - t0, 2)
        self.mf["stages"][name] = {"status": "completed", "source": source, "started_at": self.mf["stages"][name]["started_at"], "finished_at": now(), "seconds": secs,
                                   "artifacts": self.artifacts(rels), "summary": summary}
        self.save()
        self.events.emit("stage_completed", name, {"seconds": secs, "summary": summary, "artifacts": rels}, source)
        if self.on_stage:
            self.on_stage(name, source, secs)
        return None

    def _fail(self, name: str, msg: str, code: str, t0: float, tb: str = "") -> int:
        secs = round(time.monotonic() - t0, 2)
        self.mf["stages"][name] = {**self.mf["stages"].get(name, {}), "status": "failed", "finished_at": now(), "seconds": secs, "error": msg}
        self.mf["final_state"] = "FAILED"
        self.save()
        self.events.emit("stage_failed", name, {"seconds": secs, "error": msg, "code": code}, "live")
        self.events.emit("run_failed", None, {"stage": name, "error": msg}, "live")
        return EXIT.get(code, EXIT["stage_failed"])

    def _finish(self) -> int:
        fin = self.get("final")
        self.mf["final_state"] = fin["final_state"]
        self.save()
        if fin["final_state"] == "AWAITING_HUMAN_APPROVAL":
            self.events.emit("awaiting_approval", "final", {"pr_dry_run": True, "merge": "never automatic", "human_review_required": True}, fin["source"])
        self.events.emit("run_completed", None, {"final_state": fin["final_state"], "repair_source": fin["source"]}, fin["source"])
        return EXIT["ok"] if fin["final_state"] == "AWAITING_HUMAN_APPROVAL" else (EXIT["cap_hit"] if fin["final_state"] == "CAP_HIT" else EXIT["not_accepted"])

    # ---------------------------------------------------------------------------------------------------------------- stages 1 to 4
    @property
    def bug(self) -> str:
        return self.sc.bug

    @property
    def ws_root(self) -> Path:
        """Workspaces live OUTSIDE the repository tree: ``git apply`` inside a repository silently skips patch paths that do not match the working-directory prefix,
        which would leave the bug un-injected (found while building this runner)."""
        import tempfile
        return Path(tempfile.gettempdir()) / "replaysmith_demo" / self.mf["run_id"]

    @property
    def ws_buggy(self) -> Path:
        return self.ws_root / "ws_buggy"

    @property
    def ws_clean(self) -> Path:
        return self.ws_root / "ws_clean"

    def _bundle_for_offline(self) -> dict:
        try:
            return B.load(self.root, self.sc.id)
        except B.BundleError as e:
            raise RunFailed(f"--offline needs a golden bundle: {e}")

    def stage_setup(self):
        if self.offline:
            out = {"workspace": "clean derived reference app (demo-shop-l); built and leak-scanned when the bundle was recorded", "replayed_from_files": True}
            self.put("setup", out)
            return "stored", out, ["state/setup.json"]
        from replaysmith.engine.experiment import v5_hooks
        from replaysmith.engine.validation.v5_registry import EDITABLE_FILES, V5_BUGS
        from replaysmith.engine.validation.v5_workspace import build_v5_workspace
        spec = V5_BUGS[self.bug]
        build_v5_workspace(self.ws_buggy, self.root, bug_patch=self.root / spec.inject_patch, bug_id=self.bug)             # runtime-derived leak scan inside
        build_v5_workspace(self.ws_clean, self.root, bug_patch=None, bug_id=self.bug, scan=False)
        gate = [f for f in self.ws_buggy.rglob("*.py") if re.search(r"bug_mode|Controlled Benchmark|BUG-0|SEEDED", f.read_text(encoding="utf-8", errors="replace"))]
        if gate:
            raise RunFailed("the buggy workspace carries a bug gate or annotation (answer-bearing): " + ", ".join(sorted(g.name for g in gate)[:3]), "leak")
        files = [p for p in self.ws_buggy.rglob("*.py") if "tests" not in p.relative_to(self.ws_buggy).parts]
        out = {"workspace": "clean derived reference app (demo-shop-l) with the defect injected", "baseline_tree_hash": v5_hooks.baseline_tree_hash(self.ws_buggy),
               "source_files": len(files), "source_lines": sum(len(p.read_text(encoding="utf-8", errors="replace").splitlines()) for p in files),
               "editable_files": len(EDITABLE_FILES[self.bug]), "bug_gate_or_annotation_found": 0, "leak_scan": "clean", "docker_up": docker_up()}
        self.put("setup", out)
        return "live", out, ["state/setup.json"]

    def _har_path(self) -> Path:
        return self.root / self.sc.har_rel

    def stage_har(self):
        from replaysmith.workspace_api import har as H
        raw = self._har_path().read_bytes()
        rep, doc = H.report(raw, self._har_path().name)
        if not rep["valid"] or doc is None:
            raise RunFailed("HAR validation failed: " + "; ".join(rep["errors"]))
        red, n = H.redact(doc, salt=self.mf["run_id"])
        (self.out / "har").mkdir(exist_ok=True)
        (self.out / "har" / "redacted.har.json").write_text(json.dumps(red), encoding="utf-8")
        out = {"entries": rep["entries"], "relevant_entries": rep["relevant_entries"], "failing_entries": rep["failing_entries"], "redacted_values": n,
               "sha256_short": rep["sha256"][:12], "target_compatible": bool((rep.get("target") or {}).get("compatible", True)), "warnings": len(rep["warnings"])}
        self.put("har", out)
        return "fixture", out, ["har/redacted.har.json", "state/har.json"]

    def stage_detect(self):
        entries = json.loads((self.out / "har" / "redacted.har.json").read_text(encoding="utf-8"))["log"]["entries"]
        idx = max(i for i, e in enumerate(entries) if e["response"]["status"] >= 400)
        e = entries[idx]
        path = "/" + e["request"]["url"].split("://", 1)[-1].split("/", 1)[-1].split("?")[0]
        out = {"failing_entry_index": idx, "method": e["request"]["method"], "path": path, "status": e["response"]["status"], "status_class": f"{e['response']['status'] // 100}xx",
               "detector": "HTTP status >= 400 (silent wrong-value 200 responses are not detected)"}
        self.put("detect", out)
        return "fixture", out, ["state/detect.json"]

    def stage_replay(self):
        if self.offline:
            out = self._bundle_for_offline()["replay"]
            self.put("replay", out)
            return "stored", out, ["state/replay.json"]
        from replaysmith.engine.validation import replay_check
        store_dir = self.out / "store"
        shutil.rmtree(store_dir, ignore_errors=True)

        async def go():
            store, template = await replay_check.ingest_har(self._har_path(), store_dir, "demo")
            b = await replay_check.replay_once(store, template, self.ws_buggy, False, "demo-buggy")
            c = await replay_check.replay_once(store, template, self.ws_clean, False, "demo-clean")
            return template, b, c
        template, b, c = asyncio.run(go())
        if not b.reproduced:
            raise RunFailed(f"the failure did not reproduce on the buggy application ({b.assessment})")
        out = {"workflow_steps": len(template.interactions), "buggy": {"reproduced": True, "category": b.category, "http_status": b.http_status, "failing_step": b.failing_step,
                                                                         "failing_path": b.failing_path, "fingerprint_short": (b.structural_hash or "")[:16]},
               "clean_control": {"reproduced": c.reproduced, "exec_status": c.exec_status}}
        self.put("replay", out)
        return "live", out, ["state/replay.json"]

    # ---------------------------------------------------------------------------------------------------------------- stages 5 and 6
    def _pipeline_result(self) -> tuple:
        """(pipeline dict, source). stored: the committed evaluator-side pipeline output for the canonical workflow; live: the engine's own stages run now."""
        if self.analysis == "live":
            return self._live_pipeline(), "live"
        p = self.root / PIPELINE_REL / f"{self.bug}_pipeline.json"
        if not p.is_file():
            raise RunFailed(f"no stored pipeline result for {self.bug} (run with --analysis live)")
        return json.loads(p.read_text(encoding="utf-8")), "stored"

    def _live_pipeline(self) -> dict:
        sys.path.insert(0, str(self.root))
        from scripts import hb_pipeline as HP                                              # evaluator-side glue (probe scenarios, known defect) reused, not duplicated
        from replaysmith.engine.validation import pipeline_runner

        async def go():
            hunks = HP.defect_hunks(self.bug, self.ws_buggy)
            known = {"file_path": hunks[0][0].replace("src/", "", 1), "lines": hunks[0][1],
                     "total_executable_statements": HP._stmts((self.ws_buggy / hunks[0][0]).read_text(encoding="utf-8"))}
            scen, _dropped = await HP.probe_passing(self.bug, self.ws_buggy)
            return await pipeline_runner.run_pipeline(self._har_path(), self.ws_buggy, self.ws_clean, self.out / "analysis_work", scen, known, buggy_bug_mode=False)
        return asyncio.run(go())

    def stage_minimize(self):
        pipe, source = self._pipeline_result()
        rd = pipe.get("replaydd", {})
        if rd.get("status") != "OK":
            raise RunFailed(f"minimization did not complete: {rd.get('error', rd.get('status'))}")
        keep = ("original", "minimized", "kept", "is_1_minimal", "evaluations", "oracle_executions", "target_failures", "different_failures", "invalid_avoided", "duration_s")
        out = {k: rd[k] for k in keep if k in rd}
        out["algorithm"] = "ReplayDD v1 (adopted default; the v2 value-flow variant was not adopted)"
        out["reduction"] = f"{out.get('original')} -> {out.get('minimized')} interactions"
        if source == "stored":
            out["result_file"] = _ref(self.root, self.root / PIPELINE_REL / f"{self.bug}_pipeline.json")
        self.put("minimize", out)
        return source, out, ["state/minimize.json"]

    def stage_analysis(self):
        pipe, source = self._pipeline_result()
        nec, syn, loc = pipe.get("necessity", {}), pipe.get("synthesis", {}), pipe.get("localization", {})
        for nm, d in (("necessity", nec), ("synthesis", syn), ("localization", loc)):
            if d.get("status") != "OK":
                raise RunFailed(f"{nm} did not complete: {d.get('error', d.get('status'))}")
        roles = nec.get("roles", {})
        out = {
            "necessity": {"labels": roles, "distribution": {k: v for k, v in (nec.get("distribution") or {}).items() if k != "TRIGGER"}, "experiments": nec.get("experiments"),
                          "note": "only Essential / Noise / Unclear style labels are shown; the TRIGGER label is retired"},
            "regression_test": {"steps": syn.get("steps"), "verification": syn.get("verification"), "discriminating": syn.get("discriminating"),
                                "buggy_runs_failed": syn.get("buggy_runs_failed"), "fixed_runs_passed": syn.get("fixed_runs_passed"), "flakiness": syn.get("flakiness"),
                                "quality": syn.get("quality"), "runs_verified": 5},
            "localization": {"failing_tests": loc.get("failing"), "passing_tests": loc.get("passing"), "spectrum_adequacy": loc.get("spectrum_adequacy"),
                             "quality": loc.get("quality"), "top1": loc.get("top1"), "top_tie_group": loc.get("top_tie_group"), "discrimination": loc.get("discrimination"),
                             "caveat": "ties are large: the top line is a ranking interval, not a verdict"}}
        test_src = (self.root / PIPELINE_REL / f"{self.bug}_synthesized_test.py") if source == "stored" else (self.out / "analysis_work" / "synthesized_test.py")
        rels = ["state/analysis.json"]
        if test_src.is_file():
            shutil.copy(test_src, self.out / "regression_test.py")
            out["regression_test"]["file"] = "regression_test.py"
            out["regression_test"]["sha256_short"] = sha256_file(test_src)[:12]
            rels.append("regression_test.py")
        for ev, d in (("necessity_map", nec), ("regression_test_synthesis", syn), ("fault_localization", loc)):
            self.events.emit("stage_status", "analysis", {"sub_stage": ev, "seconds": d.get("seconds"), "status": "completed"}, source)
        self.put("analysis", out)
        return source, out, rels

    # ---------------------------------------------------------------------------------------------------------------- stage 7
    def stage_evidence(self):
        from replaysmith.engine.experiment import freeze_v5 as FZ
        from replaysmith.engine.repair.spec_builder_v5 import scan_leaks_v5
        spec_txt = self.root / PIPELINE_REL / "specs" / self.bug / "C1.txt"
        specs_json = self.root / PIPELINE_REL / f"{self.bug}_specs.json"
        if not spec_txt.is_file():
            raise RunFailed(f"no ReplaySmith evidence package for {self.bug}")
        text = spec_txt.read_text(encoding="utf-8")
        leaks = scan_leaks_v5(text, self.root)
        if leaks:
            raise RunFailed(f"evidence package failed the leak scan ({len(leaks)} finding(s)); run aborted", "leak")
        meta = json.loads(specs_json.read_text(encoding="utf-8"))
        c1 = meta["specs"]["C1"]
        (self.out / "evidence").mkdir(exist_ok=True)
        (self.out / "evidence" / "C1_replaysmith_evidence.txt").write_text(text, encoding="utf-8")
        self.put("evaluator_side", {"evidence_contains_defect": bool(c1.get("evidence_contains_defect")), "note": "evaluator-side covariate; never shown or exported"})
        out = {"label": "ReplaySmith evidence package", "estimated_tokens": c1.get("estimated_tokens"), "token_budget": c1.get("budget"), "sections": c1.get("sections"),
               "package_sha256": FZ.spec_packages(self.root, [self.bug], ["C1"])[f"{self.bug}/C1"], "text_sha256_short": hashlib.sha256(text.encode()).hexdigest()[:12],
               "leak_scan": "clean", "location": "evidence/C1_replaysmith_evidence.txt",
               "built_from": "stored pipeline result for the canonical workflow" if self.analysis == "stored" else "stored package (the live analysis result is not re-packaged in this version)"}
        self.put("evidence", out)
        return "stored", out, ["evidence/C1_replaysmith_evidence.txt", "state/evidence.json"]

    # ---------------------------------------------------------------------------------------------------------------- stages 8 and 9
    def stage_repair(self):
        if self.repair == "stored":
            return self._repair_stored()
        return self._repair_orchestrated()

    def _repair_stored(self):
        try:
            b = B.load(self.root, self.sc.id)
        except B.BundleError as e:
            raise RunFailed(f"--repair stored needs a golden bundle: {e}")
        source = "stored" if b["origin"] == "real" else "mock"
        rep = {**b["repair"], "origin": b["origin"], "bundle": f"{self.sc.id}.{b['origin']}.golden.json", "bundle_sha256_short": b["bundle_sha256"][:12],
               "patch_summary": b["patch_summary"], "validation": b["validation"], "model": b["repair"].get("model")}
        self.put("repair", {**rep, "source": source})
        note = "STORED RESULT replayed from a sanitized golden bundle; no model was called now" if b["origin"] == "real" else "MOCK result from the scripted mock upstream; not a model repair"
        out = {**{k: rep[k] for k in ("origin", "bundle", "bundle_sha256_short", "model", "category", "cost_inr", "cap_hit")}, "patch_summary": rep["patch_summary"], "note": note}
        return source, out, ["state/repair.json"]

    def _repair_orchestrated(self):
        from replaysmith.engine.budget import BudgetConfig, BudgetLedger, BudgetManager
        from replaysmith.engine.experiment import freeze_v5 as FZ
        from replaysmith.engine.experiment import policy_v5 as P
        from replaysmith.engine.experiment.orchestrator import OrchestratorDeps, RepairOrchestrator
        from replaysmith.engine.experiment.runner import PacedUpstream
        mock = self.repair == "mock"
        model = "mock-model" if mock else "gemini-3.8-flash"
        sel = self.out / "state" / "selection.json"
        sel.write_text(json.dumps({"study_runs": True, "selected": [self.bug]}), encoding="utf-8")
        fz = FZ.compute_freeze_v5("main", self.root, version=f"demo-{self.mf['run_id']}", model_id=model, k_main=1, selection_path=sel, allow_any_k=True)
        fz["studies"]["v5_main"]["purpose_tag"] = DEMO_PURPOSE                                  # demo spend is labelled demo, never v5_main
        fz["validation_mode"] = self.validation_mode
        fz_path = self.out / "freeze_demo.json"
        fz_path.write_text(json.dumps(fz, indent=1), encoding="utf-8")
        frozen = FZ.FrozenConfigV5.load_v5(fz_path, "v5_main")
        spec_dir = FZ.write_spec_store(self.root, self.out / "_specs", [self.bug], ["C1"])
        helper = None
        if mock:
            from replaysmith.engine.budget.upstreams import mock_upstream
            from replaysmith.engine.experiment import rehearsal_v5 as RH
            helper = RH.Harness(self.root, "pilot", 9000)
            helper.up.script = helper.script_for(self.bug, "correct")                           # evaluator-side scripted reply; the agent never sees how it was made
            cfg = RH.synthetic_budget_v5(200.0)
            cfg.allocations_inr[DEMO_PURPOSE] = 10_000.0
            ledger = BudgetLedger(self.out / "ledger")
            manager = BudgetManager(ledger, cfg, plumbing_only=True)
            upstream = PacedUpstream(mock_upstream(helper.up.url))
            experiment_id = f"demo-mock-{self.mf['run_id']}"
            overrides = {"max_tokens_ceiling": DEMO_CEILING, "request_deadline_s": 60.0}
        else:
            from replaysmith.engine.budget.upstreams import GeminiUpstream
            _load_key_for_this_process()
            reasons, cfg, ledger, _per = self.real_reasons()
            manager = BudgetManager(ledger, cfg)
            if reasons:
                raise RunFailed("real repair refused: " + " | ".join(reasons), "usage")
            upstream = PacedUpstream(GeminiUpstream(cfg, model), 0.0)
            experiment_id = DEMO_EXPERIMENT
            overrides = {"max_tokens_ceiling": DEMO_CEILING}                                    # demo setting, labelled; the 150 s request deadline stays the default
        deps = OrchestratorDeps(frozen=frozen, root=self.root, spec_dir=spec_dir, manager=manager, ledger=ledger, upstream=upstream, model_id=model, billing_mode="paid",
                                plumbing_only=mock, evidence_flags=FZ.evidence_flags_v5(self.root), proxy_overrides=overrides,
                                patch_store=self.out / "evaluator" / "agent_diffs", experiment_id=experiment_id)
        t0 = time.monotonic()
        try:
            rec = asyncio.run(RepairOrchestrator(deps).run_attempt(self.bug, "C1", 1, f"{self.mf['run_id']}-C1-a1", seed=0))
        finally:
            if helper is not None:
                helper.stop()
        wall = round(time.monotonic() - t0, 1)
        (self.out / "evaluator").mkdir(exist_ok=True)
        (self.out / "evaluator" / "attempt_record.json").write_text(json.dumps(rec, indent=1, default=str), encoding="utf-8")        # evaluator-side, never exported
        its = rec.get("iterations") or []
        tin = sum(i.get("input_tokens", 0) for i in its)
        tout = sum(i.get("output_tokens", 0) for i in its)
        think = sum(i.get("thinking_tokens", 0) for i in its)
        cap_hit = (not mock) and tout >= DEMO_CEILING - CAP_MARGIN
        diff = ""
        pdir = self.out / "evaluator" / "agent_diffs"
        for f in sorted(pdir.glob("*")) if pdir.is_dir() else []:
            if f.is_file():
                diff = f.read_text(encoding="utf-8", errors="replace")
        out = {"origin": "mock" if mock else "real", "model": model, "ceiling": DEMO_CEILING, "iterations": 1, "category": rec.get("failure_category"), "accepted": bool(rec.get("accepted")),
               "input_tokens": tin, "output_tokens": tout, "thinking_tokens": think, "cost_inr": round(sum(i.get("cost_inr", 0.0) for i in its), 6), "cost_label": COST_LABEL if not mock else "synthetic mock prices",
               "cap_hit": bool(cap_hit), "wall_seconds": wall, "signals": [i.get("signal") for i in its], "patch_summary": B.patch_summary(diff, keep_diff=not mock,
                                                                                                                                 withheld_reason="mock patch equals the evaluator-side reference fix" if mock else ""),
               "validation": self._validation_from(rec), "demo_setting_note": "ceiling 8,192 and one request are demo settings, not research results"}
        out["source"] = "mock" if mock else "live"
        self.put("repair", out)
        if not mock and diff:
            (self.out / "evaluator" / "patch.diff").write_text(diff, encoding="utf-8")
        return ("mock" if mock else "live"), {k: v for k, v in out.items() if k != "validation"}, ["state/repair.json"]

    def real_reasons(self) -> tuple:
        """(reasons the real repair must not start, budget config, ledger, worst-case INR per request). Reads the ledger; never reads the key value (presence only)."""
        from replaysmith.engine.budget import BudgetLedger
        from replaysmith.engine.experiment import policy_v5 as P
        model = "gemini-3.8-flash"
        cfg = P.v5_budget_config()
        cfg.allocations_inr = {"smoke": 10.0, "reserve": 10.0, DEMO_PURPOSE: DEMO_CAP_INR}
        ledger = BudgetLedger(self.root / "storage/budget/ledger")
        st = ledger.state()
        per = worst_case_inr(cfg, model)
        remaining = cfg.project_cap_inr * (1 - cfg.safety_margin_fraction) - st.spent_inr - st.reserved_inr
        n_demo = sum(1 for e in ledger.read_entries() if e.get("purpose") == DEMO_PURPOSE and e.get("kind") == "reserve")
        reasons = real_repair_guard(approved=self.approved, key_present=key_present(), remaining_inr=remaining, per_request_inr=per,
                                    demo_spent_inr=st.spent_by_purpose.get(DEMO_PURPOSE, 0.0), demo_requests=n_demo, docker_ok=docker_up(),
                                    price_valid_until=(cfg.price_for(model).valid_until if cfg.price_for(model) else None), today=date.today())
        return reasons, cfg, ledger, per

    def _validation_from(self, rec: dict) -> dict:
        """Stage verdicts of the frozen engine for the final candidate: the agent-visible stages by name, the held-out suite as a verdict only (its contents are never read here)."""
        its = rec.get("iterations") or [{}]
        visible = dict(its[-1].get("stages") or {})
        held = rec.get("heldout_verdict")
        stages = {**visible, **({"independent_suite": held} if held else {})}
        return {"verdict": "ACCEPTED" if rec.get("accepted") else (rec.get("failure_category") or "NOT_ACCEPTED"), "stages": stages, "ran_in": [self.validation_mode],
                "scope_violations": len(rec.get("scope_violations") or []), "files_touched": len(rec.get("files_touched") or []),
                "edit_at_defect_location": rec.get("location_matches_defect"), "independent_tests": "run evaluator-side; contents never shown"}

    def stage_validate(self):
        rep = self.get("repair")
        v = rep.get("validation") or {}
        source = rep.get("source") or "stored"
        out = {"verdict": v.get("verdict"), "stages": v.get("stages"), "ran_in": v.get("ran_in"), "independent_tests": v.get("independent_tests"),
               "category": rep.get("category"), "cap_hit": rep.get("cap_hit"), "independent_of_the_agent": True,
               "note": "validation ran inside the repair call (frozen engine, Docker mode); this stage reports its verdict" if self.repair != "stored" else "stored verdict"}
        self.put("validate", out)
        return source, out, ["state/validate.json"]

    # ---------------------------------------------------------------------------------------------------------------- stages 10 and 11
    def stage_pr_package(self):
        rep, val, ana, ev, rp = self.get("repair"), self.get("validate"), self.get("analysis"), self.get("evidence"), self.get("replay")
        (self.out / "pr").mkdir(exist_ok=True)
        branch = f"replaysmith/fix-{self.bug.lower()}-{self.mf['run_id'][5:13].lower()}"
        accepted = (val.get("verdict") == "ACCEPTED") and not rep.get("cap_hit")
        origin = rep.get("origin")
        label = {"real": "AI-generated patch (model: %s)" % rep.get("model"), "mock": "MOCK: scripted patch from the mock upstream, NOT a model repair"}.get(origin, "stored result")
        ps = rep.get("patch_summary") or {}
        body = [f"# {self.sc.ticket_title}", "", f"> **{label}. Needs human review. Dry run: nothing was pushed or opened.**", "",
                "## Evidence (ReplaySmith evidence package)",
                f"- Failure reproduced on the buggy app: HTTP {rp['buggy']['http_status']} at `{rp['buggy']['failing_path']}` (fingerprint `{rp['buggy']['fingerprint_short']}`); not reproduced on the clean app.",
                f"- Evidence package: {ev.get('estimated_tokens')} tokens, sections {ev.get('sections')}, leak scan {ev.get('leak_scan')}.",
                f"- Regression test: {ana['regression_test'].get('steps')} steps, buggy fails {ana['regression_test'].get('buggy_runs_failed')}/5, fixed passes {ana['regression_test'].get('fixed_runs_passed')}/5.",
                f"- Localization: top ranked `{ana['localization'].get('top1')}` in a tie group of {ana['localization'].get('top_tie_group')} (a ranking interval, not a verdict).", "",
                "## Patch", f"- Files: {ps.get('files')}, +{ps.get('added')} / -{ps.get('removed')}, sha256 `{(ps.get('sha256') or 'n/a')[:12]}`", "",
                "## Independent validation", f"- Verdict: **{val.get('verdict')}** (stages: {val.get('stages')}); the independent validation suite runs evaluator-side and its contents are never shown.", "",
                "## Risks", "- The model patch may pass the checks and still be wrong in a way the tests do not cover; the independent suite is written by the same team that wrote the benchmark.",
                "- Supported targets are DemoShop, TaskBoard and demo-shop-l only; the repair agent ran on the host with network egress limited to the budget proxy (weaker than Docker isolation).",
                "- CI on the sandbox repository was green on the buggy main until a regression test is added.", "",
                "## Approval", "A human must review and approve. ReplaySmith never merges."]
        (self.out / "pr" / "PR_BODY.md").write_text("\n".join(body) + "\n", encoding="utf-8")
        rels = ["pr/PR_BODY.md", "pr/branch.txt"]
        (self.out / "pr" / "branch.txt").write_text(branch + "\n", encoding="utf-8")
        if (self.out / "regression_test.py").is_file():
            shutil.copy(self.out / "regression_test.py", self.out / "pr" / "regression_test.py")
            rels.append("pr/regression_test.py")
        diff = (self.out / "evaluator" / "patch.diff") if (self.out / "evaluator" / "patch.diff").is_file() else None
        if self.repair == "stored" and origin == "real":
            pd = B.private_diff(self.root, self.sc.id)
            if pd:
                (self.out / "pr" / "patch.diff").write_text(pd, encoding="utf-8")
                rels.append("pr/patch.diff")
        elif diff is not None:
            shutil.copy(diff, self.out / "pr" / "patch.diff")
            rels.append("pr/patch.diff")
        out = {"branch": branch, "dry_run": True, "pushed": False, "pr_opened": False, "body": "pr/PR_BODY.md", "commits_planned": 2,
               "commit_plan": ["1: regression test only (CI expected red on the buggy main)", "2: model patch (CI expected green)"], "patch_file_present": "pr/patch.diff" in rels,
               "ready_for_review": bool(accepted), "label": label}
        self.put("pr_package", out)
        return ("mock" if origin == "mock" else "live" if self.repair != "stored" else "stored"), out, rels + ["state/pr_package.json"]

    def stage_final(self):
        rep, val = self.get("repair"), self.get("validate")
        accepted = val.get("verdict") == "ACCEPTED"
        if rep.get("cap_hit"):
            state = "CAP_HIT"
        elif accepted:
            state = "AWAITING_HUMAN_APPROVAL"
        else:
            state = "NOT_ACCEPTED_BY_VALIDATION"
        source = "mock" if rep.get("origin") == "mock" else ("live" if self.repair == "real" else "stored")
        out = {"final_state": state, "source": source, "merge": "never automatic", "pr": "dry run only", "human_approval_required": True,
               "tokens": {"input": rep.get("input_tokens"), "output": rep.get("output_tokens"), "thinking": rep.get("thinking_tokens")}, "cost_inr": rep.get("cost_inr"),
               "cost_label": rep.get("cost_label")}
        self.put("final", out)
        return source, out, ["state/final.json"]


# --------------------------------------------------------------------------------------------------------------------------- preflight
def _port_free(port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sk:
        sk.settimeout(0.3)
        return sk.connect_ex(("127.0.0.1", port)) != 0


def preflight(root: Optional[Path] = None) -> dict:
    """Everything the paid step needs, as plain facts (booleans and numbers). Run as a subprocess by the UI API so the API never touches the key."""
    root = root or repo_root()
    ro = Run.__new__(Run)
    ro.root, ro.approved = root, True                     # 'approved' is the owner's separate typed confirmation: judged by the API, not here
    reasons, cfg, ledger, per = Run.real_reasons(ro)
    st = ledger.state()
    model = "gemini-3.8-flash"
    price = cfg.price_for(model)
    n_demo = sum(1 for e in ledger.read_entries() if e.get("purpose") == DEMO_PURPOSE and e.get("kind") == "reserve")
    usable = cfg.project_cap_inr * (1 - cfg.safety_margin_fraction) - st.spent_inr - st.reserved_inr
    ports = {str(p): _port_free(p) for p in (8001, 8002, 8041)}
    return {"key_present": key_present(), "model": model, "price_valid_until": str(price.valid_until) if price else None, "today": date.today().isoformat(),
            "spent_inr": round(st.spent_inr, 4), "usable_remaining_inr": round(usable, 2), "worst_case_inr_per_request": round(per, 4), "ceiling": DEMO_CEILING,
            "demo_spent_inr": round(st.spent_by_purpose.get(DEMO_PURPOSE, 0.0), 4), "demo_cap_inr": DEMO_CAP_INR, "demo_requests": n_demo, "demo_max_requests": DEMO_MAX_REQUESTS,
            "docker_up": docker_up(), "ports_free": ports, "ready_for_real": not reasons,
            "blocking_reasons": [r for r in reasons if "--i-have-approval" not in r],
            "awake_reminder": "Keep the laptop on the charger with sleep disabled before a live run.", "cost_label": COST_LABEL}


# ---------------------------------------------------------------------------------------------------------------------- golden export
def export_bundle(out: Path, allow_mock: bool = False, root: Optional[Path] = None) -> Path:
    """Write a sanitized golden bundle from a finished run. Only an ACCEPTED, non-cap-hit, leak-clean run is exported; a failed or cap-hit run never is."""
    root = root or repo_root()
    out = Path(out)
    mf = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    if mf["repair"] == "stored":
        raise B.BundleError("a stored replay is not exported again")
    if mf.get("final_state") != "AWAITING_HUMAN_APPROVAL":
        raise B.BundleError(f"run is '{mf.get('final_state')}': only an accepted run is exported as a golden bundle")
    st = lambda n: json.loads((out / "state" / f"{n}.json").read_text(encoding="utf-8"))          # noqa: E731
    rep, val, ev, ana, rp = st("repair"), st("validate"), st("evidence"), st("analysis"), st("replay")
    if rep["origin"] == "mock" and not allow_mock:
        raise B.BundleError("this is a MOCK run: pass allow_mock to export a mock-origin fixture bundle")
    if rep.get("cap_hit") or val.get("verdict") != "ACCEPTED":
        raise B.BundleError("cap-hit or not-accepted runs are never exported")
    text = (out / "evidence" / "C1_replaysmith_evidence.txt").read_text(encoding="utf-8")
    keys = ("model", "ceiling", "iterations", "category", "accepted", "input_tokens", "output_tokens", "thinking_tokens", "cost_inr", "cost_label", "cap_hit", "wall_seconds", "signals", "demo_setting_note")
    bundle = {"scenario": mf["scenario"], "bug": mf["bug"], "origin": rep["origin"], "created_at": now(), "label": "ReplaySmith evidence package",
              "source_run": mf["run_id"], "repair": {k: rep.get(k) for k in keys}, "patch_summary": rep["patch_summary"],
              "validation": {"verdict": val["verdict"], "stages": val.get("stages"), "ran_in": val.get("ran_in"), "independent_tests": "run evaluator-side; contents never shown"},
              "evidence": {"package_sha256": ev["package_sha256"], "estimated_tokens": ev.get("estimated_tokens"), "sections": ev.get("sections"), "leak_scan": ev.get("leak_scan"), "text": text},
              "replay": rp, "analysis": ana,
              "timeline": [{"stage": n, "seconds": s.get("seconds"), "source": s.get("source")} for n, s in mf["stages"].items()],
              "claims": "end-to-end pipeline with independent validation and a human approval gate; no effect-size claim"}
    diff = (out / "evaluator" / "patch.diff").read_text(encoding="utf-8") if (out / "evaluator" / "patch.diff").is_file() else None
    return B.save(root, bundle, private_diff=diff)


# -------------------------------------------------------------------------------------------------------------------------- CLI
def status(out: Path) -> dict:
    mf = json.loads((Path(out) / "manifest.json").read_text(encoding="utf-8"))
    return {"run_id": mf["run_id"], "scenario": mf["scenario"], "repair": mf["repair"], "analysis": mf["analysis"], "final_state": mf["final_state"],
            "stages": {n: {k: s.get(k) for k in ("status", "source", "seconds", "error")} for n, s in mf["stages"].items()}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="replaysmith.demo.e2e")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--scenario", required=True, choices=sorted(SCENARIOS))
    r.add_argument("--repair", required=True, choices=["mock", "stored", "real"])
    r.add_argument("--analysis", default="stored", choices=["stored", "live"])
    r.add_argument("--validation-mode", default="docker", choices=["docker", "host"])
    r.add_argument("--offline", action="store_true", help="replay files only: no workspace, no app, no Docker, no model (needs --repair stored)")
    for s in (r, sub.add_parser("resume")):
        s.add_argument("--out", required=True)
        s.add_argument("--stop-after", choices=STAGES)
        s.add_argument("--i-have-approval", action="store_true")
    sub.add_parser("status").add_argument("--out", required=True)
    sub.add_parser("preflight")
    ex = sub.add_parser("export")
    ex.add_argument("--out", required=True)
    ex.add_argument("--allow-mock", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "status":
            print(json.dumps(status(Path(a.out)), indent=1))
            return 0
        if a.cmd == "preflight":
            print(json.dumps(preflight()))
            return 0
        if a.cmd == "export":
            print(export_bundle(Path(a.out), a.allow_mock))
            return 0
        out = Path(a.out)
        if a.cmd == "run":
            if (out / "manifest.json").exists():
                print("run directory already holds a run; use 'resume' (or choose a new --out)", file=sys.stderr)
                return EXIT["usage"]
            run = Run(out, SCENARIOS[a.scenario], a.repair, a.analysis, a.i_have_approval, a.validation_mode, offline=a.offline)
        else:
            if not (out / "manifest.json").exists():
                print("nothing to resume at that --out", file=sys.stderr)
                return EXIT["usage"]
            run = Run(out, approved=a.i_have_approval)
        code = run.execute(a.stop_after)
        print(json.dumps(status(out), indent=1))
        return code
    except RunFailed as e:
        print(f"refused: {e}", file=sys.stderr)
        return EXIT.get(e.code, EXIT["usage"])
    except B.BundleError as e:
        print(f"not exported: {e}", file=sys.stderr)
        return EXIT["not_accepted"]


if __name__ == "__main__":
    raise SystemExit(main())
