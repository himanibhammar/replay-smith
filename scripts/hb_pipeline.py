"""Evaluator-side: run the EXISTING ReplaySmith pipeline on the v5 harder-bug candidates up to evidence-package building (no repair).

Glue only; no pipeline code is edited and nothing is tuned on these bugs. Steps (resumable, sequential; port 8001/8041 are used):
  1. reproduction check of all recorded workflows: REPRODUCED on the buggy app, not reproduced on the clean app
  2. canonical workflow per bug: replay -> ReplayDD -> Necessity Map -> regression synthesis -> spectrum localisation (validation.pipeline_runner)
  3. C0 / C0R / C1 packages with leak scans, token sizes, and the evaluator-side evidence_contains_defect

    python scripts/hb_pipeline.py [--bug HB-001 ...] [--skip-repro] [--out storage/research/v5/pipeline]
"""
from __future__ import annotations

import argparse
import ast
import asyncio
import json
import re
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "backend" / "src"))
from replaysmith.engine.repair.evidence_loader import bundle_from_artifacts                      # noqa: E402
from replaysmith.engine.repair.spec_builder_v5 import ARMS_V5, RawObservation, V5Evidence, V5SpecBuilder  # noqa: E402
from replaysmith.engine.validation import pipeline_runner, replay_check                            # noqa: E402
from replaysmith.engine.validation.v5_registry import DEFECT_FILES, EDITABLE_FILES, V5_BUGS, reference_fix  # noqa: E402
from replaysmith.engine.validation.v5_workspace import build_v5_workspace                          # noqa: E402

TITLES = {"HB-001": "Checkout is rejected after items are removed from a discounted cart",
          "HB-002": "Cannot add items to the cart after cancelling an order",
          "HB-003": "Checkout fails with a server error for some discounted baskets",
          "HB-004": "Checkout is rejected after the session token is refreshed"}
API = "/api/v1"
KB, MOUSE, DESK = 1, 2, 4


# ------------------------------------------------------------------ localisation scenarios (generic passing suite; failing variants per bug)
async def _login(c):
    r = await c.post(f"{API}/auth/login", json={"email": "alice@example.com", "password": "AlicePassword123!"})
    c.headers["Authorization"] = "Bearer " + r.json()["data"]["access_token"]


async def _add(c, pid, qty=1):
    return await c.post(f"{API}/cart/items", json={"product_id": pid, "quantity": qty})


async def _item(c, pid):
    return next(i["id"] for i in (await c.get(f"{API}/cart")).json()["data"]["items"] if i["product_id"] == pid)


def scenarios(bug: str) -> dict:
    async def p_browse(c): await _login(c); return (await c.get(f"{API}/products")).status_code != 200
    async def p_plain_checkout(c): await _login(c); await _add(c, MOUSE, 2); return (await c.post(f"{API}/checkout")).status_code != 201
    async def p_coupon_checkout(c):
        await _login(c); await _add(c, KB); await _add(c, MOUSE); await c.post(f"{API}/cart/apply-coupon", json={"code": "FLAT200"}); return (await c.post(f"{API}/checkout")).status_code != 201
    async def p_shipping(c): await _login(c); await _add(c, MOUSE); return (await c.put(f"{API}/cart/shipping", json={"method": "express"})).status_code != 200
    async def p_cancel_single(c):
        await _login(c); await _add(c, MOUSE); oid = (await c.post(f"{API}/checkout")).json()["data"]["id"]; return (await c.post(f"{API}/orders/{oid}/cancel")).status_code != 200
    async def p_refresh_plain(c):
        await _login(c); await _add(c, MOUSE); r = await c.post(f"{API}/auth/refresh"); c.headers["Authorization"] = "Bearer " + r.json()["data"]["access_token"]
        return (await c.post(f"{API}/checkout")).status_code != 201
    async def p_edit_nocoupon(c):
        await _login(c); await _add(c, KB); await _add(c, MOUSE); await c.delete(f"{API}/cart/items/{await _item(c, KB)}"); return (await c.post(f"{API}/checkout")).status_code != 201
    async def p_loyalty(c): await _login(c); return (await c.get(f"{API}/loyalty")).status_code != 200
    passing = {"browse": p_browse, "plain_checkout": p_plain_checkout, "coupon_checkout": p_coupon_checkout, "shipping": p_shipping,
               "cancel_single": p_cancel_single, "refresh_plain": p_refresh_plain, "edit_nocoupon": p_edit_nocoupon, "loyalty": p_loyalty}
    if bug == "HB-001":
        async def f_a(c):
            await _login(c); await _add(c, KB); await _add(c, MOUSE); await c.post(f"{API}/cart/apply-coupon", json={"code": "FLAT200"})
            await c.delete(f"{API}/cart/items/{await _item(c, KB)}"); return (await c.post(f"{API}/checkout")).status_code >= 400
        async def f_b(c):
            await _login(c); await _add(c, KB); await _add(c, DESK); await c.post(f"{API}/cart/apply-coupon", json={"code": "FLAT200"})
            await c.delete(f"{API}/cart/items/{await _item(c, KB)}"); return (await c.post(f"{API}/checkout")).status_code >= 400
    elif bug == "HB-002":
        async def _seq(c, q):
            await _login(c); await _add(c, MOUSE, q); oid = (await c.post(f"{API}/checkout")).json()["data"]["id"]; await c.post(f"{API}/orders/{oid}/cancel")
            return (await _add(c, MOUSE, 45)).status_code >= 400
        async def f_a(c): return await _seq(c, 12)
        async def f_b(c): return await _seq(c, 15)
    elif bug == "HB-003":
        async def f_a(c):
            await _login(c); await _add(c, KB); await _add(c, DESK); await c.post(f"{API}/cart/apply-coupon", json={"code": "FLAT200"}); return (await c.post(f"{API}/checkout")).status_code >= 400
        async def f_b(c):
            await _login(c); await _add(c, KB); await _add(c, MOUSE); await _add(c, DESK); await c.post(f"{API}/cart/apply-coupon", json={"code": "FLAT200"}); return (await c.post(f"{API}/checkout")).status_code >= 400
    else:
        async def _seq(c, extra):
            await _login(c); await _add(c, KB)
            if extra:
                await _add(c, MOUSE)
            await c.post(f"{API}/cart/apply-coupon", json={"code": "FLAT200"})
            r = await c.post(f"{API}/auth/refresh"); c.headers["Authorization"] = "Bearer " + r.json()["data"]["access_token"]
            return (await c.post(f"{API}/checkout")).status_code >= 400
        async def f_a(c): return await _seq(c, False)
        async def f_b(c): return await _seq(c, True)
    return {"failing": {"fail_a": f_a, "fail_b": f_b}, "passing": passing}


async def probe_passing(bug: str, buggy_ws: Path) -> tuple:
    """Standard spectrum-localisation definition: a PASSING test is one that passes on the buggy app. Candidate scenarios that observe the failure symptom on the
    buggy app are not passing tests; they are dropped (and recorded), never edited to pass. Evaluator-side glue only; the pipeline code is untouched."""
    import httpx
    from replaysmith.engine.validation.pipeline_runner import WorkspaceProcessEnvironment
    scen = scenarios(bug)
    env = WorkspaceProcessEnvironment(buggy_ws, 8043, force_bug_mode=False)
    base = await env.start(bug_mode=False)
    kept, dropped = {}, []
    try:
        assert await env.wait_ready(40)
        for name, fn in scen["passing"].items():
            await env.reset_state()
            async with httpx.AsyncClient(base_url=base, timeout=15.0) as c:
                failed = await fn(c)
            if failed:
                dropped.append(name)
            else:
                kept[name] = fn
    finally:
        await env.stop()
    scen["passing"] = {k: v for k, v in scen["passing"].items() if k not in dropped}
    return scen, dropped


# ------------------------------------------------------------------ evaluator-side truth
def defect_hunks(bug: str, buggy_ws: Path) -> list:
    """[(workspace-relative file, [buggy-file line numbers the fix removes/changes], enclosing function)] from the reference fix."""
    path, lines, old, out = None, [], 0, []
    for ln in reference_fix(bug, ROOT).read_text(encoding="utf-8").splitlines() + ["--- a/__end__"]:
        if ln.startswith("--- a/"):
            if path and lines:
                out.append((path, lines))
            path, lines = ln[6:].strip(), []
        elif ln.startswith("@@"):
            m = re.match(r"@@ -(\d+)", ln)
            old = int(m.group(1)) if m else 0
        elif ln.startswith("-") and not ln.startswith("---"):
            lines.append(old); old += 1
        elif ln.startswith(" "):
            old += 1
    res = []
    for path, lines in out:
        if path == "__end__":
            continue
        src = (buggy_ws / path).read_text(encoding="utf-8")
        res.append((path, lines, _enclosing(src, lines[0])))
    return res


def _enclosing(source: str, line: int):
    best = None
    for n in ast.walk(ast.parse(source)):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.lineno <= line <= (n.end_lineno or n.lineno):
            if best is None or n.lineno >= best.lineno:
                best = n
    return best.name if best else None


def _stmts(source: str) -> int:
    return sum(1 for n in ast.walk(ast.parse(source)) if isinstance(n, ast.stmt))


_LOC = re.compile(r"- (\S+?):(\d+) score=")


def assess_arm(text: str, hunks: list, buggy_ws: Path, bug: str) -> dict:
    """Does the package NAME the defect file/function (anywhere), and does its localisation section point into a defect function?"""
    names_file = [h[0] for h in hunks if h[0].split("/")[-1] in text or h[0].split("src/", 1)[-1] in text]
    names_func = [h[2] for h in hunks if h[2] and re.search(rf"\b{re.escape(h[2])}\b", text)]
    loc_hits = []
    for f, ln in _LOC.findall(text):
        for path, _, func in hunks:
            if f.replace("\\", "/").split("src/", 1)[-1] == path.split("src/", 1)[-1] and func and _enclosing((buggy_ws / path).read_text(encoding="utf-8"), int(ln)) == func:
                loc_hits.append(f"{f}:{ln}")
    editable = set(EDITABLE_FILES[bug])
    return {"names_defect_file": bool(names_file), "names_defect_function": bool(names_func), "evidence_contains_defect": bool(loc_hits), "localization_hits": loc_hits,
            "defect_file_in_editable_set": all(h[0] in editable for h in hunks)}


def raw_from_har(har: Path) -> V5Evidence:
    entries = json.loads(har.read_text(encoding="utf-8"))["log"]["entries"]
    path = lambda u: "/" + u.split("://", 1)[-1].split("/", 1)[-1].split("?")[0]      # noqa: E731
    raw, trace = [], []
    for e in entries:
        body = None
        pd = e["request"].get("postData")
        if pd and pd.get("text"):
            try:
                body = json.loads(pd["text"])
            except ValueError:
                body = {"raw": pd["text"][:200]}
        raw.append(RawObservation(e["request"]["method"], path(e["request"]["url"]), e["response"]["status"], body))
        trace.append(f"{e['request']['method']} {path(e['request']['url'])} -> {e['response']['status']}")
    fail = next(e for e in reversed(entries) if e["response"]["status"] >= 400)
    try:
        resp = json.loads(fail["response"]["content"]["text"])
    except Exception:
        resp = None
    return V5Evidence("", {"method": fail["request"]["method"], "path": path(fail["request"]["url"]), "status": fail["response"]["status"]}, trace, raw, resp)


# ------------------------------------------------------------------ stages
async def reproduction_check(bug: str, buggy_ws: Path, fixed_ws: Path, wl: list, out: Path) -> dict:
    rows = []
    for w in wl:
        har = ROOT / "storage/research/v5/workloads" / w["har"]
        store_dir = Path(tempfile.mkdtemp(prefix="hbrep_"))
        store, template = await replay_check.ingest_har(har, store_dir, "hb")
        b = await replay_check.replay_once(store, template, buggy_ws, False, "hb-b")
        f = await replay_check.replay_once(store, template, fixed_ws, False, "hb-f")
        rows.append({"har": w["har"], "buggy_reproduced": b.reproduced, "buggy_status": b.http_status, "buggy_fingerprint": b.structural_hash,
                     "clean_reproduced": f.reproduced, "clean_exec": f.exec_status, "clean_failure_status": f.http_status})
        print(f"  [repro] {w['har']}: buggy reproduced={b.reproduced} (HTTP {b.http_status}); clean reproduced={f.reproduced} exec={f.exec_status}", flush=True)
        shutil.rmtree(store_dir, ignore_errors=True)
    fp = {r["buggy_fingerprint"] for r in rows if r["buggy_reproduced"]}
    summary = {"workflows": len(rows), "buggy_reproduced": sum(r["buggy_reproduced"] for r in rows), "clean_not_reproduced": sum(not r["clean_reproduced"] for r in rows),
               "clean_completed": sum(r["clean_exec"] == "COMPLETED" for r in rows), "distinct_fingerprints": len(fp), "rows": rows}
    (out / f"{bug}_reproduction.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return summary


async def run_bug(bug: str, a) -> None:
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    spec = V5_BUGS[bug]
    buggy_ws = Path(tempfile.mkdtemp(prefix="hbp_b_")) / "w"
    fixed_ws = Path(tempfile.mkdtemp(prefix="hbp_f_")) / "w"
    build_v5_workspace(buggy_ws, ROOT, bug_patch=ROOT / spec.inject_patch, bug_id=bug)
    build_v5_workspace(fixed_ws, ROOT, bug_patch=None, bug_id=bug, scan=False)
    wl = [w for w in json.loads((ROOT / "storage/research/v5/workloads/workloads.json").read_text())["workloads"] if w["bug"] == bug]
    try:
        if not a.skip_repro and not (out / f"{bug}_reproduction.json").exists():
            s = await reproduction_check(bug, buggy_ws, fixed_ws, wl, out)
            print(f"[repro] {bug}: buggy reproduced {s['buggy_reproduced']}/{s['workflows']}, clean not reproduced {s['clean_not_reproduced']}/{s['workflows']}, distinct fingerprints {s['distinct_fingerprints']}", flush=True)
        pf = out / f"{bug}_pipeline.json"
        canonical = ROOT / spec.har
        hunks = defect_hunks(bug, buggy_ws)
        if not pf.exists():
            known = {"file_path": hunks[0][0].replace("src/", "", 1), "lines": hunks[0][1],
                     "total_executable_statements": _stmts((buggy_ws / hunks[0][0]).read_text(encoding="utf-8"))}
            work = out / "work" / bug
            shutil.rmtree(work, ignore_errors=True)
            t0 = time.monotonic()
            scen, dropped = await probe_passing(bug, buggy_ws)
            print(f"[probe] {bug}: passing scenarios kept {sorted(scen['passing'])}, dropped (fail on the buggy app) {dropped}", flush=True)
            pipe = await pipeline_runner.run_pipeline(canonical, buggy_ws, fixed_ws, work, scen, known, buggy_bug_mode=False)
            pipe["seconds"] = round(time.monotonic() - t0, 1)
            pipe["dropped_passing_scenarios"] = dropped
            pf.write_text(json.dumps(pipe, indent=1, default=str), encoding="utf-8")
            synth = pipe.get("synthesis", {}).get("test_file")
            if synth and Path(synth).exists():
                shutil.copy(synth, out / f"{bug}_synthesized_test.py")
            print(f"[pipe] {bug}: repro={pipe.get('reproduction', {}).get('assessment')} rdd={pipe.get('replaydd', {}).get('status')} nec={pipe.get('necessity', {}).get('status')} "
                  f"syn={pipe.get('synthesis', {}).get('status')} loc={pipe.get('localization', {}).get('status')} {pipe['seconds']}s", flush=True)
        pipe = json.loads(pf.read_text(encoding="utf-8"))
        test_file = out / f"{bug}_synthesized_test.py"
        builder = V5SpecBuilder(ROOT)
        base = raw_from_har(canonical)
        base.title = TITLES[bug]
        pr = {"reproduction": pipe.get("reproduction", {}), "replaydd": pipe.get("replaydd", {}), "necessity": pipe.get("necessity", {}),
              "localization": {"top1": pipe.get("localization", {}).get("top1"), "top_tie_group": pipe.get("localization", {}).get("top_tie_group")} if pipe.get("localization", {}).get("top1") else {}}
        base.bundle = bundle_from_artifacts(canonical, pr, test_file if test_file.exists() else None, list(EDITABLE_FILES[bug]), TITLES[bug], None)
        specs, store = {}, out / "specs" / bug
        store.mkdir(parents=True, exist_ok=True)
        for arm in ARMS_V5:
            try:
                s = builder.build(base, arm, list(EDITABLE_FILES[bug]))
            except Exception as e:                                  # SpecLeakError / SpecBudgetError are findings
                specs[arm] = {"error": f"{type(e).__name__}: {str(e)[:240]}"}
                continue
            (store / f"{arm}.txt").write_text(s.task_message, encoding="utf-8")
            specs[arm] = {"estimated_tokens": s.estimated_tokens, "budget": s.budget_tokens, "hash": s.content_hash, "sections": s.sections, "dropped": s.dropped_sections,
                          "leak_scan": "clean", "has_failing_test_section": "test_assertions" in s.sections, **assess_arm(s.task_message, hunks, buggy_ws, bug)}
            print(f"[spec] {bug} {arm}: {s.estimated_tokens}/{s.budget_tokens} tokens, names_file={specs[arm]['names_defect_file']} names_function={specs[arm]['names_defect_function']} "
                  f"evidence_contains_defect={specs[arm]['evidence_contains_defect']} sections={s.sections}", flush=True)
        (out / f"{bug}_specs.json").write_text(json.dumps({"bug": bug, "defect": [{"file": h[0], "lines": h[1], "function": h[2]} for h in hunks], "specs": specs}, indent=1), encoding="utf-8")
    except Exception:
        (out / f"{bug}_ERROR.txt").write_text(traceback.format_exc(), encoding="utf-8")
        print(f"[ERROR] {bug}: see {bug}_ERROR.txt", flush=True)
    finally:
        shutil.rmtree(buggy_ws.parent, ignore_errors=True)
        shutil.rmtree(fixed_ws.parent, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bug", action="append")
    ap.add_argument("--skip-repro", action="store_true")
    ap.add_argument("--out", default="storage/research/v5/pipeline")
    a = ap.parse_args()
    for bug in V5_BUGS:
        if a.bug and bug not in a.bug:
            continue
        asyncio.run(run_bug(bug, a))


if __name__ == "__main__":
    main()
