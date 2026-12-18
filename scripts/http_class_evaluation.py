"""EVALUATOR-SIDE evaluation of the two pre-registered HTTP-class improvements (docs/research/PREREG_http_class_improvement.md).

  loc            localization, old vs new, DemoShop BUG-001/002/003 (port 8041) and TaskBoard TB-001..003 (port 8041). Coverage is collected ONCE per bug;
                 both modes analyse the same executions. Also checks that old mode on BUG-001 reproduces the canonical report's ranking.
  nec-demoshop   Necessity Map old vs new on the three DemoShop workflows (port 8001), full analysis each time.
  nec-taskboard  Necessity Map NEW mode on the 30 TaskBoard workloads (port 8001); the old-mode labels are read from the stored pipeline run.
  summarize      writes storage/research/http_class_improvement/summary.json and summary.md.

Ground truth is read evaluator-side only. Nothing here is fed into any agent package. No model, no network beyond 127.0.0.1.
"""
import argparse
import ast
import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/backend/src"))
sys.path.insert(0, str(ROOT / "scripts"))
OUT = ROOT / "storage/research/http_class_improvement"
CANON_LOC = ROOT / "storage/benchmarks/localization/loc_demoshop_bug001_report.json"
TB_RUN = ROOT / "storage/research/taskboard/run_v2"

import httpx                                                                         # noqa: E402

A = {"email": "alice@example.com", "password": "AlicePassword123!"}
B = {"email": "bob@example.com", "password": "BobPassword123!"}
CO = {"shipping_address": "1 Test Road", "payment_method": "credit_card"}
DEFECT = {"BUG-001": ("demo_shop/services/checkout_service.py", [134]), "BUG-002": ("demo_shop/services/cart_service.py", [78]), "BUG-003": ("demo_shop/services/checkout_service.py", [188])}
TRUE_TRIGGER = {"BUG-001": 8, "BUG-002": 4, "BUG-003": 4}          # ground-truth trigger step index (BUG-003: the earlier checkout, not the failing add)


# ------------------------------------------------------------------------------------------------ localization scenarios
async def _login(c, who):
    r = await c.post("/api/v1/auth/login", json=who)
    c.headers["Authorization"] = "Bearer " + r.json()["data"]["access_token"]


async def _add(c, pid, q): return await c.post("/api/v1/cart/items", json={"product_id": pid, "quantity": q})
async def _co(c): return await c.post("/api/v1/checkout", json=CO)


def bug001_scenarios() -> dict:
    """The benchmark scenario set of test_localization_demoshop_benchmark.py: 2 failing (FLAT200 checkout), 5 passing."""
    async def fa(c):
        await _login(c, A); await _add(c, 1, 1); await _add(c, 4, 1)
        await c.post("/api/v1/cart/apply-coupon", json={"code": "FLAT200"}); return (await _co(c)).status_code == 500

    async def fb(c):
        await _login(c, B); await _add(c, 2, 1); await _add(c, 3, 1)
        await c.post("/api/v1/cart/apply-coupon", json={"code": "FLAT200"}); return (await _co(c)).status_code == 500

    async def p_auth(c): return (await c.post("/api/v1/auth/login", json=A)).status_code != 200
    async def p_cat(c): a = await c.get("/api/v1/products"); b = await c.get("/api/v1/products/1"); return a.status_code != 200 or b.status_code != 200
    async def p_cart(c): await _login(c, A); await _add(c, 1, 1); return (await c.get("/api/v1/cart")).status_code != 200
    async def p_co(c): await _login(c, A); await _add(c, 1, 1); return (await _co(c)).status_code != 201

    async def p_pct(c):
        await _login(c, A); await _add(c, 1, 1)
        await c.post("/api/v1/cart/apply-coupon", json={"code": "WELCOME10"}); return (await _co(c)).status_code != 201
    return {"failing": {"fail_a": fa, "fail_b": fb}, "passing": {"auth": p_auth, "catalog": p_cat, "cart": p_cart, "checkout": p_co, "percent_coupon": p_pct}}


def demoshop_scenarios(bug: str) -> dict:
    if bug == "BUG-001":
        return bug001_scenarios()
    import http_class_diagnosis as d
    return d.scenarios(bug)


async def collect(env, adapter_cls, collector, scen, revision, adapter_kw):
    from replaysmith.engine.localization.models import TestExecutionOutcome
    base = env.base_url
    adapter = adapter_cls(base_url=base, collector=collector, **adapter_kw)
    execs = []
    assert await env.wait_ready(40)
    for kind in ("failing", "passing"):
        for name, fn in scen[kind].items():
            await env.reset_state()
            adapter.start_coverage(session_id=f"s_{name}")
            async with httpx.AsyncClient(base_url=base, timeout=15.0) as c:
                failed = await fn(c)
            raw = adapter.stop_coverage(session_id=f"s_{name}").get("data", {})
            if (kind == "failing") != failed:
                raise AssertionError(f"scenario {name}: expected {kind}, observed failed={failed}")
            execs.append(collector.build_test_execution_coverage(
                execution_id=f"exec_{name}", test_name=name, outcome=TestExecutionOutcome.FAILED if failed else TestExecutionOutcome.PASSED, raw_coverage_data=raw,
                test_type="synthesized_regression" if kind == "failing" else "regression", source_revision=revision, application_variant="buggy",
                environment_id="local-8041", exit_code=1 if failed else 0))
    return execs


def _fn_at(src: str, line: int):
    best = None
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.lineno <= line <= (n.end_lineno or n.lineno):
            if best is None or n.lineno > best.lineno:
                best = n
    return best.name if best else None


def loc_metrics(report, ws: Path, defect_file: str, defect_lines: list[int], src_prefix: str) -> dict:
    te = report.tie_aware_evaluation or {}
    ranks = report.rankings
    top_score = ranks[0].ochiai_score if ranks else None
    group = [r for r in ranks if r.ochiai_score == top_score and (r.ef, r.ep) == (ranks[0].ef, ranks[0].ep)] if ranks else []
    src_cache: dict = {}

    def fn_of(r):
        p = ws / src_prefix / r.file_path
        if str(p) not in src_cache:
            src_cache[str(p)] = p.read_text(encoding="utf-8") if p.is_file() else ""
        return _fn_at(src_cache[str(p)], r.line_number) if src_cache[str(p)] else None
    dsrc = (ws / src_prefix / defect_file).read_text(encoding="utf-8")
    dfn = _fn_at(dsrc, defect_lines[0])
    in_def = lambda r: r.file_path == defect_file and fn_of(r) == dfn           # noqa: E731
    return {"rank_interval": te.get("rank_interval"), "defect_tie_group_size": te.get("tie_group_size"), "in_top_tie_group": te.get("in_top_tie_group"),
            "top_tie_group_size": len(group), "top1": f"{ranks[0].file_path}:{ranks[0].line_number}" if ranks else None,
            "top1_in_defect_function": bool(ranks) and in_def(ranks[0]), "all_top_group_in_defect_function": bool(group) and all(in_def(r) for r in group),
            "any_top_group_in_defect_function": any(in_def(r) for r in group), "defect_function": dfn, "n_ranked_lines": len(ranks)}


async def loc_one(bug: str, set_name: str) -> list[dict]:
    from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
    from replaysmith.engine.localization.collector.coverage_collector import CoverageCollector
    from replaysmith.engine.localization.collector.execution_adapter import TargetCoverageAdapter
    from replaysmith.engine.localization.models import LocalizationConfiguration
    from replaysmith.engine.localization.service.localization_service import FaultLocalizationService
    tmp = Path(tempfile.mkdtemp(prefix="hc_loc_"))
    collector = CoverageCollector()
    try:
        if set_name == "demoshop":
            from replaysmith.engine.validation.bugs import BUGS
            from replaysmith.engine.validation.replay_check import WorkspaceProcessEnvironment
            from replaysmith.engine.validation.workspace import build_agent_workspace
            spec = BUGS[bug]
            ws = tmp / "ws"
            build_agent_workspace(ws, bug_patch=(ROOT / spec.inject_patch) if spec.inject_patch else None)
            env = WorkspaceProcessEnvironment(ws, 8041, force_bug_mode=spec.runtime_flag)
            await env.start(bug_mode=spec.runtime_flag)
            filt, kw, prefix, rev = "demo_shop/services/", {}, "src", "demo-shop"
            dfile, dlines = DEFECT[bug]
            scen = demoshop_scenarios(bug)
        else:
            import taskboard_pipeline as tp
            import taskboard_validate as tv
            tp.install_glue()
            ws = tv.workspace()
            tv.apply(ws, tp.INJ / f"{bug.replace('-', '_')}_inject.patch")
            known = tp.truth(bug, ws)
            dfile, dlines = known["file"].replace("src/", "", 1), known["lines"]
            env = tp.TBEnv(ws, 8041, force_bug_mode=False)
            await env.start(bug_mode=False)
            filt, kw, prefix, rev = "task_board/", {"admin_email": tp.TB_ADMIN, "admin_password": tp.TB_ADMIN_PW}, "src", "taskboard-seeded"
            scen = tp.scenarios(bug)
        try:
            execs = await collect(env, TargetCoverageAdapter, collector, scen, rev, kw)
        finally:
            await env.stop()
        svc = FaultLocalizationService(artifact_store=WorkflowArtifactStore(base_dir=tmp / "store"), source_roots=[ws / prefix])
        known_info = {"file_path": dfile, "lines": dlines}
        rows = []
        for mode, flag in (("old", False), ("new", True)):
            cfg = LocalizationConfiguration(include_source_context=False, max_rankings=2000, min_ochiai_threshold=0.0, source_root_filter=filt,
                                            strict_single_revision=True, control_dependence_propagation=flag)
            rep = svc.analyze_executions(executions=execs, configuration=cfg, workflow_id=f"wf_{bug}", known_defect_info=known_info)
            row = {"set": set_name, "bug": bug, "mode": mode, "failing": len(scen["failing"]), "passing": len(scen["passing"]),
                   "defect": {"file": dfile, "lines": dlines}, **loc_metrics(rep, ws, dfile, dlines, prefix)}
            if bug == "BUG-001" and mode == "old":                      # bit-for-bit check of the default path against the canonical stored report
                canon_cfg = LocalizationConfiguration(include_source_context=True, context_window_size=5, max_rankings=30, min_ochiai_threshold=0.0,
                                                      source_root_filter="demo_shop/services/", strict_single_revision=True)
                crep = svc.analyze_executions(executions=execs, configuration=canon_cfg, workflow_id="wf_check", known_defect_info={"file_path": dfile, "lines": [134], "total_executable_statements": 53})
                mine = [(r.file_path, r.line_number, r.ochiai_score, r.ef, r.ep) for r in crep.rankings]
                stored = json.loads(CANON_LOC.read_text(encoding="utf-8"))["rankings"]
                theirs = [(r["file_path"], r["line_number"], r["ochiai_score"], r["ef"], r["ep"]) for r in stored]
                row["old_mode_matches_canonical_report_rankings"] = mine == theirs
                row["canonical_rank_rows"] = len(theirs)
                if mine != theirs:
                    row["canonical_mismatch_first_rows"] = {"mine": mine[:5], "stored": theirs[:5]}
            rows.append(row)
        return rows
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cmd_loc(a):
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / "loc_rows.json"
    rows = json.loads(f.read_text()) if f.exists() else []
    done = {(r["bug"], r["mode"]) for r in rows}
    for set_name, bugs in (("demoshop", ["BUG-001", "BUG-002", "BUG-003"]), ("taskboard", ["TB-001", "TB-002", "TB-003"])):
        if a.sets != "all" and a.sets != set_name:
            continue
        for bug in bugs:
            if (bug, "old") in done:
                continue
            try:
                new = asyncio.run(loc_one(bug, set_name))
            except Exception as e:
                new = [{"set": set_name, "bug": bug, "mode": "ERROR", "error": f"{type(e).__name__}: {str(e)[:300]}", "trace": traceback.format_exc()[-600:]}]
            rows += new
            f.write_text(json.dumps(rows, indent=1))
            for r in new:
                print(f"[loc] {bug} {r['mode']}: {r.get('rank_interval')} top_group={r.get('top_tie_group_size')} in_top={r.get('in_top_tie_group')} fn_ok={r.get('all_top_group_in_defect_function')} {r.get('error','')}", flush=True)


# ------------------------------------------------------------------------------------------------ necessity
async def nec_run(har: Path, ws: Path, bug_mode: bool, flag: bool, work: Path, port_env_cls, secret: str) -> dict:
    from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
    from replaysmith.engine.necessity.models.report import NecessityAnalysisConfiguration
    from replaysmith.engine.necessity.services.necessity_service import NecessityService
    from replaysmith.engine.validation import replay_check
    store = WorkflowArtifactStore(base_dir=work / "store")
    _, template = await replay_check.ingest_har(har, work / "store", "eval-har")
    rep = await replay_check.replay_once(store, template, ws, bug_mode, "eval-repro")
    if not rep.reproduced:
        return {"status": "NOT_REPRODUCED"}
    env = port_env_cls(ws, 8001, force_bug_mode=bug_mode)
    await env.start(bug_mode=bug_mode)
    t0 = time.monotonic()
    try:
        assert await env.wait_ready(40)
        cfg = NecessityAnalysisConfiguration(enable_deletion=True, enable_substitution=False, enable_state_injection=False, enable_trigger_isolation=True,
                                             enable_symptom_isolation=True, secret_bindings={"password": secret}, execution_timeout_seconds=30.0, http_class_aware=flag)
        r = await NecessityService(artifact_store=store).run_analysis(workflow_id=template.workflow_id, target_failure_hash=rep.structural_hash, config=cfg,
                                                                      environment=env, authorized_target_origin=replay_check.ORIGIN, persist_report=False)
    finally:
        await env.stop()
    ids = [x.interaction_id for x in template.interactions]
    roles = {f"i{ids.index(c.interaction_id)}": c.primary_role.value for c in r.classifications}
    return {"status": "OK", "roles": roles, "experiments": r.total_experiments, "failing_step": rep.failing_step, "seconds": round(time.monotonic() - t0, 1)}


def cmd_nec_demoshop(a):
    from replaysmith.engine.validation.bugs import BUGS
    from replaysmith.engine.validation.replay_check import WorkspaceProcessEnvironment
    from replaysmith.engine.validation.workspace import build_agent_workspace
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / "nec_demoshop.json"
    rows = json.loads(f.read_text()) if f.exists() else []
    done = {(r["bug"], r["mode"]) for r in rows}
    for bug in ("BUG-001", "BUG-002", "BUG-003"):
        spec = BUGS[bug]
        for mode, flag in (("old", False), ("new", True)):
            if (bug, mode) in done:
                continue
            tmp = Path(tempfile.mkdtemp(prefix="hc_nec_"))
            try:
                ws = tmp / "ws"
                build_agent_workspace(ws, bug_patch=(ROOT / spec.inject_patch) if spec.inject_patch else None)
                res = asyncio.run(nec_run(ROOT / spec.har, ws, spec.runtime_flag, flag, tmp / "work", WorkspaceProcessEnvironment, "AlicePassword123!"))
            except Exception as e:
                res = {"status": "ERROR", "error": f"{type(e).__name__}: {str(e)[:300]}", "trace": traceback.format_exc()[-500:]}
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            res.update({"set": "demoshop", "bug": bug, "mode": mode, "true_trigger": f"i{TRUE_TRIGGER[bug]}"})
            rows.append(res)
            f.write_text(json.dumps(rows, indent=1))
            print(f"[nec] {bug} {mode}: {res.get('status')} triggers={[k for k, v in (res.get('roles') or {}).items() if v == 'TRIGGER']} exps={res.get('experiments')} {res.get('seconds')}s", flush=True)


def cmd_nec_taskboard(a):
    import taskboard_pipeline as tp
    import taskboard_validate as tv
    tp.install_glue()
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / "nec_taskboard_new.json"
    rows = json.loads(f.read_text()) if f.exists() else []
    done = {r["workload"] for r in rows}
    wls = json.loads((ROOT / "storage/research/taskboard/workloads/workloads.json").read_text())["workloads"]
    for bug in ("TB-001", "TB-002", "TB-003"):
        ws = tv.workspace()
        tv.apply(ws, tp.INJ / f"{bug.replace('-', '_')}_inject.patch")
        try:
            for w in [x for x in wls if x["bug"] == bug][: a.per_bug]:
                if w["har"] in done:
                    continue
                tmp = Path(tempfile.mkdtemp(prefix="hc_nectb_"))
                try:
                    res = asyncio.run(nec_run(ROOT / "storage/research/taskboard/workloads" / w["har"], ws, False, True, tmp, tp.TBEnv, tp.TB_PW))
                except Exception as e:
                    res = {"status": "ERROR", "error": f"{type(e).__name__}: {str(e)[:300]}", "trace": traceback.format_exc()[-500:]}
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
                res.update({"set": "taskboard", "bug": bug, "mode": "new", "workload": w["har"]})
                res["necessity_vs_truth"] = tp.necessity_vs_truth(w, {"necessity": res}) if res.get("status") == "OK" else None
                rows.append(res)
                f.write_text(json.dumps(rows, indent=1))
                print(f"[nec-tb] {w['har']}: {res.get('status')} triggers={[k for k, v in (res.get('roles') or {}).items() if v == 'TRIGGER']} exps={res.get('experiments')} {res.get('seconds')}s", flush=True)
        finally:
            shutil.rmtree(ws, ignore_errors=True)


# ------------------------------------------------------------------------------------------------ summary
def _triggers(roles: dict) -> list[str]:
    return sorted(k for k, v in (roles or {}).items() if v == "TRIGGER")


def cmd_summarize(a):
    loc = json.loads((OUT / "loc_rows.json").read_text()) if (OUT / "loc_rows.json").exists() else []
    nd = json.loads((OUT / "nec_demoshop.json").read_text()) if (OUT / "nec_demoshop.json").exists() else []
    nt = json.loads((OUT / "nec_taskboard_new.json").read_text()) if (OUT / "nec_taskboard_new.json").exists() else []
    wls = {w["har"]: w for w in json.loads((ROOT / "storage/research/taskboard/workloads/workloads.json").read_text())["workloads"]}
    rows = []
    for r in loc:
        rows.append({"set": r["set"], "bug": r["bug"], "mode": r["mode"], "metric": "localization", "rank_interval": r.get("rank_interval"), "tie_group": r.get("defect_tie_group_size"),
                     "defect_in_top_tie_group": r.get("in_top_tie_group"), "top_tie_group_size": r.get("top_tie_group_size"), "top1_in_defect_function": r.get("top1_in_defect_function"),
                     "all_top_group_in_defect_function": r.get("all_top_group_in_defect_function"), "any_top_group_in_defect_function": r.get("any_top_group_in_defect_function"), "error": r.get("error")})
    for r in nd:
        t = _triggers(r.get("roles"))
        truth = r["true_trigger"]
        rows.append({"set": "demoshop", "bug": r["bug"], "mode": r["mode"], "metric": "necessity", "trigger_identified": truth in t, "false_triggers": len([x for x in t if x != truth]),
                     "triggers": t, "experiments": r.get("experiments"), "status": r.get("status")})
    tb_old = {}
    for p in sorted((TB_RUN / "pipeline").glob("TB-*_TB-*.json")):
        d = json.loads(p.read_text())
        tb_old[d["workload"]] = d
    per = {}
    for r in nt:
        d = tb_old.get(r["workload"])
        if not d or r.get("status") != "OK":
            continue
        w = wls[r["workload"]]
        truth_i = [f"i{s['i']}" for s in w["steps"] if s["role"] == "trigger"]
        o, n = _triggers((d["stages"].get("necessity") or {}).get("roles")), _triggers(r["roles"])
        for mode, t, exps in (("old", o, (d["stages"].get("necessity") or {}).get("experiments")), ("new", n, r.get("experiments"))):
            e = per.setdefault((r["bug"], mode), {"n": 0, "trigger_identified": 0, "false_triggers": 0, "experiments": 0})
            e["n"] += 1
            e["trigger_identified"] += int(bool(truth_i) and all(x in t for x in truth_i))
            e["false_triggers"] += len([x for x in t if x not in truth_i])
            e["experiments"] += exps or 0
    for (bug, mode), e in sorted(per.items()):
        rows.append({"set": "taskboard", "bug": bug, "mode": mode, "metric": "necessity", **e})
    (OUT / "summary.json").write_text(json.dumps({"rows": rows}, indent=1))
    md = ["# HTTP-class improvements: old vs new (descriptive; no p-values)", "", "Pre-registration: `docs/research/PREREG_http_class_improvement.md`. Old = default behaviour; new = the two opt-in flags.", "",
          "## Localization (one scenario suite per bug; rank interval over all covered lines)", "",
          "| set | bug | mode | defect rank interval | defect tie group | top tie group size | defect in top tie group | top-1 line in defect function | all top-group lines in defect function |", "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if r["metric"] == "localization":
            md.append(f"| {r['set']} | {r['bug']} | {r['mode']} | {r['rank_interval']} | {r['tie_group']} | {r['top_tie_group_size']} | {r['defect_in_top_tie_group']} | {r['top1_in_defect_function']} | {r['all_top_group_in_defect_function']} |")
    md += ["", "## Necessity Map (trigger identification)", "", "| set | bug | mode | n | ground-truth trigger labelled TRIGGER | false TRIGGER labels | experiments |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        if r["metric"] == "necessity":
            n = r.get("n", 1)
            ti = r["trigger_identified"] if r["set"] == "taskboard" else ("yes" if r["trigger_identified"] else "no")
            md.append(f"| {r['set']} | {r['bug']} | {r['mode']} | {n} | {ti} | {r['false_triggers']} | {r.get('experiments')} |")
    canon = [r for r in loc if r["bug"] == "BUG-001" and r["mode"] == "old"]
    if canon:
        md += ["", f"Old mode on BUG-001 reproduces the canonical stored localization report's ranking: **{canon[0].get('old_mode_matches_canonical_report_rankings')}** ({canon[0].get('canonical_rank_rows')} rows compared)."]
    (OUT / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("loc")
    p.add_argument("--sets", default="all", choices=["all", "demoshop", "taskboard"])
    p.set_defaults(fn=cmd_loc)
    sub.add_parser("nec-demoshop").set_defaults(fn=cmd_nec_demoshop)
    p = sub.add_parser("nec-taskboard")
    p.add_argument("--per-bug", type=int, default=10)
    p.set_defaults(fn=cmd_nec_taskboard)
    sub.add_parser("summarize").set_defaults(fn=cmd_summarize)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
