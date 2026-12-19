"""Run the EXISTING ReplaySmith pipeline stages on the TaskBoard generalization set, up to evidence-package building (no repair step).

This file is glue only. It does not modify any pipeline code: it subclasses the workspace environment (different ASGI module, admin
credentials and DB file), overrides DemoShop-specific defaults at runtime (password binding), and re-implements the localization
*driver* (scenarios + source filter) for TaskBoard. The pipeline is NOT tuned on TaskBoard; whatever fails is reported.

Stages per workload (10 per bug, recorded against the buggy app): replay -> ReplayDD -> Necessity Map -> regression synthesis (all via
validation.pipeline_runner.run_pipeline). Per bug (scenarios are workload independent): spectrum localization. Then C0/C1/C2 specs + leak scan
+ evaluator-side evidence_contains_defect. Port 8001 is used by the replay target, so nothing else may run on it.
usage: python scripts/taskboard_pipeline.py [--per-bug N] [--bugs TB-001 ...] [--out DIR]
"""
import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/backend/src"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("TARGET_ADMIN_EMAIL", "admin@taskboard.internal")
os.environ.setdefault("TARGET_ADMIN_PASSWORD", "AdminPass123!")
os.environ.setdefault("DEMOSHOP_ADMIN_PASSWORD", "AdminPass123!")
# The synthesized tests read the user password from DEMOSHOP_PASSWORD; the synthesis test runner only defaults it to DemoShop's password when unset.
os.environ.setdefault("DEMOSHOP_PASSWORD", "AlicePass123!")
os.environ.setdefault("TEST_PASSWORD", "AlicePass123!")

import httpx                                                    # noqa: E402
import taskboard_validate as tv                                 # noqa: E402
from replaysmith.engine.validation import pipeline_runner, replay_check   # noqa: E402

TB_PW, TB_ADMIN, TB_ADMIN_PW = "AlicePass123!", "admin@taskboard.internal", "AdminPass123!"
GT = ROOT / "storage/benchmarks/ground_truth_taskboard"
INJ = ROOT / "taskboard-app/benchmarks/injected"
TITLES = {"TB-001": "Project summary page shows an internal error after archiving a task",
          "TB-002": "Task detail page fails after reassigning a task whose only comment was removed",
          "TB-003": "Cannot create the fifth task in a project"}


class TBEnv(replay_check.WorkspaceProcessEnvironment):
    """Serve <workspace>/src as task_board.main:app with a private SQLite file; admin reset with TaskBoard's admin account."""

    async def start(self, bug_mode: bool = False) -> str:
        self._bug_mode = False
        await self.stop()
        env = os.environ.copy()
        env.update(ENVIRONMENT="testing", PYTHONPATH=str(self.workspace / "src"), TASKBOARD_DB=str(Path(self._tmp, "e.db")))
        self._log = open(Path(self._tmp, "uvicorn.log"), "wb")
        self._proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "uvicorn", "task_board.main:app", "--host", self.host, "--port", str(self.port),
                                                          "--log-level", "warning", env=env, cwd=self._tmp, stdout=self._log, stderr=asyncio.subprocess.STDOUT)
        return self.base_url

    async def reset_state(self, seed_id=None) -> bool:
        async with httpx.AsyncClient(timeout=5.0, transport=httpx.AsyncHTTPTransport(local_address="0.0.0.0")) as c:
            try:
                r = await c.post(f"{self.base_url}/api/v1/auth/login", json={"email": TB_ADMIN, "password": TB_ADMIN_PW})
                if r.status_code != 200:
                    return False
                tok = r.json()["data"]["access_token"]
                return (await c.post(f"{self.base_url}/api/v1/admin/reset", headers={"Authorization": f"Bearer {tok}"})).status_code == 200
            except Exception:
                return False


FLAGS_ON = False


def install_flags(v2_flows=True):
    """Opt-in flags for the evidence-quality comparison (Prompt 32, Task E): glue only, no engine file is edited."""
    global FLAGS_ON
    FLAGS_ON = True
    import flow_eval_lib as FL

    async def ingest_v2(har_path, store_dir, name):
        return FL.ingest_mode(har_path, store_dir, name, "v2")
    if v2_flows:                      # NOTE (Prompt 32): with v2 templates the synthesizer emits unresolved {{value...}} placeholders in URLs, so synthesis fails
        pipeline_runner.ingest_har = ingest_v2
    import replaysmith.engine.synthesis.models.synthesis_report as sr
    Orig = sr.SynthesisConfiguration

    class NullSafeCfg(Orig):
        def __init__(self, **kw):
            kw["null_safe"] = True
            super().__init__(**kw)
    sr.SynthesisConfiguration = NullSafeCfg


def install_glue():
    replay_check.WorkspaceProcessEnvironment = TBEnv
    pipeline_runner.WorkspaceProcessEnvironment = TBEnv
    replay_check.replay_once.__defaults__ = (TB_PW,)
    import replaysmith.engine.necessity.models.report as nr
    Orig = nr.NecessityAnalysisConfiguration

    class TBNec(Orig):
        def __init__(self, **kw):
            kw["secret_bindings"] = {"password": TB_PW}
            super().__init__(**kw)
    nr.NecessityAnalysisConfiguration = TBNec
    import replaysmith.engine.minimization.models.configuration as mc
    OrigM = mc.MinimizationConfiguration

    class TBMin(OrigM):
        def __init__(self, **kw):
            kw["secret_bindings"] = {"password": TB_PW}
            super().__init__(**kw)
    mc.MinimizationConfiguration = TBMin


# ------------------------------------------------------------------ localization scenarios (generic suite; failing variants per bug)
async def _login(c, email="alice@example.com", pw=TB_PW):
    r = await c.post("/api/v1/auth/login", json={"email": email, "password": pw})
    c.headers["Authorization"] = "Bearer " + r.json()["data"]["access_token"]


async def _mk(c, title="t"):
    return (await c.post("/api/v1/projects/1/tasks", json={"title": title})).json()["data"]["id"]


def scenarios(bug: str) -> dict:
    async def p_projects(c): await _login(c); return (await c.get("/api/v1/projects")).status_code != 200
    async def p_task_flow(c):
        await _login(c); t = await _mk(c); await c.patch(f"/api/v1/tasks/{t}", json={"title": "x"}); return (await c.get(f"/api/v1/tasks/{t}")).status_code != 200
    async def p_comment(c):
        await _login(c); t = await _mk(c); await c.post(f"/api/v1/tasks/{t}/comments", json={"text": "hi"}); return (await c.get(f"/api/v1/tasks/{t}/comments")).status_code != 200
    async def p_summary(c):
        await _login(c); await _mk(c, "a"); await _mk(c, "b"); return (await c.get("/api/v1/projects/1/summary")).status_code != 200
    async def p_assign(c):
        await _login(c); t = await _mk(c); await c.put(f"/api/v1/tasks/{t}/assignee", json={"user_id": 3}); return (await c.get(f"/api/v1/tasks/{t}/assignees")).status_code != 200
    async def p_archive_list(c):
        await _login(c); t = await _mk(c); await c.post(f"/api/v1/tasks/{t}/archive"); return (await c.get("/api/v1/projects/1/tasks")).status_code != 200
    passing = {"projects": p_projects, "task_flow": p_task_flow, "comment": p_comment, "summary": p_summary, "assign": p_assign, "archive_list": p_archive_list}
    if bug == "TB-001":
        async def f_a(c): await _login(c); t = await _mk(c); await c.post(f"/api/v1/tasks/{t}/archive"); return (await c.get("/api/v1/projects/1/summary")).status_code >= 500
        async def f_b(c):
            await _login(c); await _mk(c, "a"); t = await _mk(c, "b"); await _mk(c, "c"); await c.post(f"/api/v1/tasks/{t}/archive")
            return (await c.get("/api/v1/projects/1/summary")).status_code >= 500
    elif bug == "TB-002":
        async def _seq(c, a1, a2):
            await _login(c); t = await _mk(c); await c.put(f"/api/v1/tasks/{t}/assignee", json={"user_id": a1})
            cid = (await c.post(f"/api/v1/tasks/{t}/comments", json={"text": "wip"})).json()["data"]["id"]
            await c.delete(f"/api/v1/comments/{cid}"); await c.put(f"/api/v1/tasks/{t}/assignee", json={"user_id": a2})
            return (await c.get(f"/api/v1/tasks/{t}")).status_code >= 500
        async def f_a(c): return await _seq(c, 3, 2)
        async def f_b(c): return await _seq(c, 2, 3)
    else:
        async def f_a(c):
            await _login(c)
            for i in range(4): await _mk(c, f"t{i}")
            return (await c.post("/api/v1/projects/1/tasks", json={"title": "fifth"})).status_code == 429
        async def f_b(c):
            await _login(c)
            for i in range(4): await _mk(c, f"u{i}")
            await c.get("/api/v1/projects/1/tasks")
            return (await c.post("/api/v1/projects/1/tasks", json={"title": "fifth"})).status_code == 429
    return {"failing": {"fail_a": f_a, "fail_b": f_b}, "passing": passing}


async def localize(bug: str, buggy_ws: Path, known: dict, work: Path) -> dict:
    from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
    from replaysmith.engine.localization.collector.coverage_collector import CoverageCollector
    from replaysmith.engine.localization.collector.execution_adapter import TargetCoverageAdapter
    from replaysmith.engine.localization.models import LocalizationConfiguration, TestExecutionOutcome
    from replaysmith.engine.localization.service.localization_service import FaultLocalizationService
    store = WorkflowArtifactStore(base_dir=work / "store_loc")
    scen = scenarios(bug)
    env = TBEnv(buggy_ws, 8041, force_bug_mode=False)
    base = await env.start(bug_mode=False)
    collector = CoverageCollector()
    adapter = TargetCoverageAdapter(base_url=base, collector=collector, admin_email=TB_ADMIN, admin_password=TB_ADMIN_PW)
    execs = []
    try:
        assert await env.wait_ready(40)
        st = adapter.check_status()
        assert st.get("data", {}).get("available") is True or st.get("available") is True, f"coverage unavailable: {st}"
        for kind in ("failing", "passing"):
            for name, fn in scen[kind].items():
                await env.reset_state()
                sid = f"sess_{name}"
                adapter.start_coverage(session_id=sid)
                async with httpx.AsyncClient(base_url=base, timeout=15.0) as c:
                    failed = await fn(c)
                raw = adapter.stop_coverage(session_id=sid).get("data", {})
                if (kind == "failing") != failed:
                    raise AssertionError(f"scenario {name} expected {kind} but observed failed={failed}")
                execs.append(collector.build_test_execution_coverage(
                    execution_id=f"exec_{name}", test_name=name, outcome=TestExecutionOutcome.FAILED if failed else TestExecutionOutcome.PASSED, raw_coverage_data=raw,
                    test_type="synthesized_regression" if kind == "failing" else "regression", source_revision="taskboard-seeded", application_variant="buggy",
                    environment_id="local-8041", exit_code=1 if failed else 0))
    finally:
        await env.stop()
    svc = FaultLocalizationService(artifact_store=store, source_roots=[buggy_ws / "src"])
    cfg = LocalizationConfiguration(include_source_context=True, context_window_size=5, max_rankings=30, min_ochiai_threshold=0.0,
                                    source_root_filter="task_board/", strict_single_revision=True, control_dependence_propagation=FLAGS_ON)
    rep = svc.analyze_executions(executions=execs, configuration=cfg, workflow_id="wf_taskboard", known_defect_info=known)
    te = rep.tie_aware_evaluation or {}
    top = rep.top_1_location
    ds = rep.discrimination_summary
    ranks = [{"file": r.file_path, "line": r.line_number, "score": r.ochiai_score, "ef": r.ef, "ep": r.ep} for r in rep.rankings[:10]]
    return {"failing": len(scen["failing"]), "passing": len(scen["passing"]), "spectrum_adequacy": rep.evidence_summary.spectrum_adequacy.value,
            "top1": f"{top.file_path}:{top.line_number}" if top is not None and hasattr(top, "line_number") else str(top),
            "discrimination": ds.grade.value if ds else None, "top_tie_group": ds.highest_scoring_tie_group_size if ds else None,
            "defect_distinguishable": ds.is_defect_distinguishable if ds else None, "tie_aware": {k: te[k] for k in list(te)[:14]}, "top10": ranks}


# ------------------------------------------------------------------ evaluator-side helpers
def truth(bug: str, buggy_ws: Path) -> dict:
    from replaysmith.engine.validation.evidence_validity import defect_from_fix_patch, enclosing_function
    file, lines = defect_from_fix_patch((GT / bug / "fix.patch").read_text(encoding="utf-8"))
    src = (buggy_ws / file).read_text(encoding="utf-8")
    import ast
    n_stmts = sum(1 for n in ast.walk(ast.parse(src)) if isinstance(n, ast.stmt))
    return {"file": file, "lines": lines, "function": enclosing_function(src, lines[0]), "total_executable_statements": n_stmts}


def tb_leaks(text: str, evidence_text: str) -> list[str]:
    """Extra leak scan against TaskBoard ground truth (the builder's own scan only knows DemoShop's)."""
    norm = lambda s: re.sub(r"\s+", " ", s).strip().lower()           # noqa: E731
    ev, n_text, hits = norm(evidence_text), norm(text), 0
    files = [p for p in GT.rglob("*") if p.is_file() and p.suffix in (".patch", ".py")] + list(INJ.glob("*.patch"))
    for p in files:
        for line in p.read_text(encoding="utf-8").splitlines():
            if p.suffix == ".patch" and not (line.startswith(("+", "-")) and not line.startswith(("+++", "---"))):
                continue
            n = norm(line.lstrip("+-"))
            if len(n) >= 40 and n not in ev and n in n_text:
                hits += 1
    return [f"{hits} line(s) copied from TaskBoard ground truth"] if hits else []


def build_specs(bug: str, wl: dict, pipe: dict, loc: dict, buggy_ws: Path, work: Path) -> dict:
    from replaysmith.engine.repair.evidence_loader import bundle_from_artifacts
    from replaysmith.engine.repair.spec_builder import RepairSpecificationBuilder
    from replaysmith.engine.validation.evidence_validity import enclosing_function, named_locations, _norm_file
    t = truth(bug, buggy_ws)
    pool = sorted(p.relative_to(buggy_ws).as_posix() for p in (buggy_ws / "src/task_board").glob("*.py") if p.name not in ("__init__.py", "main.py", "admin.py"))
    pr = {"reproduction": pipe.get("reproduction", {}), "replaydd": pipe.get("replaydd", {}), "necessity": pipe.get("necessity", {}),
          "localization": {"top1": loc.get("top1"), "top_tie_group": loc.get("top_tie_group")} if loc.get("top1") else {}}
    test_file = Path(pipe["synthesis"]["test_file"]) if pipe.get("synthesis", {}).get("test_file") and Path(pipe["synthesis"]["test_file"]).exists() else None
    har = Path(wl["har_path"]) if "har_path" in wl else ROOT / "storage/research/taskboard/workloads" / wl["har"]
    ev = bundle_from_artifacts(har, pr, test_file, pool, TITLES[bug], None)
    ev.oracle_location = {"file": t["file"], "function": t["function"]}
    src = (buggy_ws / t["file"]).read_text(encoding="utf-8")
    builder, out = RepairSpecificationBuilder(ROOT), {}
    for c in ("C0", "C1", "C2"):
        try:
            s = builder.build(ev, c)
        except Exception as e:                                  # SpecLeakError / SpecBudgetError are findings
            out[c] = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
            continue
        ev_text = " ".join([" ".join(ev.trace), json.dumps(ev.failing_request or {}), str(ev.symptom.get("message", ""))])
        locs = named_locations(s.task_message)
        hit_file = [l for l in locs if _norm_file(l["file"]) == _norm_file(t["file"])]
        hit_func = [l for l in hit_file if (l.get("function") if l["line"] is None else enclosing_function(src, l["line"])) == t["function"]]
        out[c] = {"estimated_tokens": s.estimated_tokens, "hash": s.content_hash, "sections": s.sections, "dropped": s.dropped_sections,
                  "leaks_builder": [], "leaks_taskboard": tb_leaks(s.task_message, ev_text), "named_locations": locs,
                  "named_file_contains_defect": bool(hit_file), "evidence_contains_defect": bool(hit_func),
                  "has_failing_test_section": "test_assertions" in s.sections}
    return out


def necessity_vs_truth(wl: dict, pipe: dict) -> dict:
    roles = (pipe.get("necessity") or {}).get("roles") or {}
    steps = wl["steps"]
    want = {"login": "SETUP", "essential": "SETUP", "trigger": "TRIGGER", "symptom": "SYMPTOM", "noise": "NOISE"}
    rows = []
    for s in steps:
        got = roles.get(f"i{s['i']}")
        rows.append({"i": s["i"], "key": s["key"], "truth_role": s["role"], "expected": want[s["role"]], "got": got,
                     "match": got == want[s["role"]] or (s["role"] == "symptom" and got in ("SYMPTOM", "UNCLEAR"))})
    trig = [r for r in rows if r["truth_role"] == "trigger"]
    return {"rows": rows, "trigger_identified": bool(trig) and all(r["got"] == "TRIGGER" for r in trig), "triggers_labelled": sum(1 for r in rows if r["got"] == "TRIGGER"),
            "noise_recall": _frac([r for r in rows if r["truth_role"] == "noise"], lambda r: r["got"] == "NOISE"),
            "setup_recall": _frac([r for r in rows if r["truth_role"] in ("essential", "login")], lambda r: r["got"] == "SETUP")}


def _frac(rs, f):
    return None if not rs else sum(1 for r in rs if f(r)) / len(rs)


def replaydd_vs_truth(wl: dict, pipe: dict) -> dict:
    kept = {int(k[1:]) for k in ((pipe.get("replaydd") or {}).get("kept") or [])}
    need = {s["i"] for s in wl["steps"] if s["role"] in ("login", "essential", "trigger", "symptom")}
    return {"kept": sorted(kept), "essential": sorted(need), "exact": kept == need, "missing_essential": sorted(need - kept), "extra_kept": sorted(kept - need)}


async def amain(a):
    install_glue()
    out = ROOT / a.out
    (out / "pipeline").mkdir(parents=True, exist_ok=True)
    if a.workloads_json:
        import final_guard
        wls = json.loads(Path(a.workloads_json).read_text())
        final_guard.check_paths([w["har_path"] for w in wls])
    else:
        wls = json.loads((out.parent / "workloads" / "workloads.json").read_text())["workloads"]
    fixed_ws = tv.workspace()
    for bug in a.bugs:
        buggy_ws = tv.workspace()
        tv.apply(buggy_ws, INJ / f"{bug.replace('-', '_')}_inject.patch")
        known = truth(bug, buggy_ws)
        locf = out / "pipeline" / f"{bug}_localization.json"
        if not locf.exists():
            t0 = time.monotonic()
            try:
                loc = await localize(bug, buggy_ws, {"file_path": known["file"].replace("src/", "", 1), "lines": known["lines"], "total_executable_statements": known["total_executable_statements"]},
                                     out / "work" / bug)
                loc["status"] = "OK"
            except Exception as e:
                loc = {"status": "ERROR", "error": f"{type(e).__name__}: {str(e)[:400]}", "trace": traceback.format_exc()[-900:]}
            loc["seconds"] = round(time.monotonic() - t0, 1)
            locf.write_text(json.dumps(loc, indent=1))
            print(f"[loc] {bug}: {loc.get('status')} top1={loc.get('top1')} tie={loc.get('top_tie_group')}", flush=True)
        loc = json.loads(locf.read_text())
        mine = [w for w in wls if w["bug"] == bug][: a.per_bug]
        for w in mine:
            rf = out / "pipeline" / f"{bug}_{w['har'][:-4]}.json"
            if rf.exists():
                continue
            work = out / "work" / bug / w["har"][:-4]
            shutil.rmtree(work, ignore_errors=True)
            t0 = time.monotonic()
            pipe = await pipeline_runner.run_pipeline(Path(w["har_path"]) if "har_path" in w else ROOT / "storage/research/taskboard/workloads" / w["har"], buggy_ws, fixed_ws, work, None, None, buggy_bug_mode=False)
            rec = {"bug": bug, "workload": w["har"], "length": w["length"], "stages": pipe, "truth_defect": known}
            if pipe.get("reproduction", {}).get("assessment") == "REPRODUCED":
                rec["replaydd_vs_truth"] = replaydd_vs_truth(w, pipe)
                rec["necessity_vs_truth"] = necessity_vs_truth(w, pipe)
                try:
                    rec["specs"] = build_specs(bug, w, pipe, loc, buggy_ws, work)
                except Exception as e:
                    rec["specs"] = {"error": f"{type(e).__name__}: {str(e)[:300]}", "trace": traceback.format_exc()[-700:]}
            rec["seconds"] = round(time.monotonic() - t0, 1)
            rf.write_text(json.dumps(rec, indent=1, default=str))
            print(f"[wl] {bug} {w['har']} repro={pipe.get('reproduction', {}).get('assessment')} "
                  f"rdd={pipe.get('replaydd', {}).get('status')} nec={pipe.get('necessity', {}).get('status')} syn={pipe.get('synthesis', {}).get('status')} {rec['seconds']}s", flush=True)
            if not os.environ.get("TB_KEEP_WORK"):                 # debugging aid: keep per-workload files (synthesized test, stores)
                shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(buggy_ws, ignore_errors=True)
    shutil.rmtree(fixed_ws, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-bug", type=int, default=10)
    ap.add_argument("--bugs", nargs="+", default=tv.BUGS)
    ap.add_argument("--out", default="storage/research/taskboard/run")
    ap.add_argument("--workloads-json", default=None, help="explicit list [{bug, har_path, regime, length, steps}] (guarded final evaluation)")
    ap.add_argument("--flags", choices=["off", "on", "nullsafe"], default="off",
                    help="nullsafe = null-safe synthesis + control-dependence localization, v1 ingest; on = the Prompt 32 opt-in flags: value-flow v2 templates/graph, null-safe synthesis, and (Prompt 31) control-dependence localization")
    a = ap.parse_args()
    if a.flags in ("on", "nullsafe"):
        install_flags(v2_flows=(a.flags == "on"))
    asyncio.run(amain(a))


if __name__ == "__main__":
    main()
