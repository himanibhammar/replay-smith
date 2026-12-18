"""EVALUATOR-SIDE diagnosis helper (Prompt 31, Task 3): spectra for the tuning bugs BUG-002 / BUG-003.

Re-runs the SAME localization scenarios as storage/benchmarks/ground_truth/run_pipeline_bug.py (copied, not modified) against the buggy
DemoShop workspace on port 8041, but keeps the full per-line spectrum (ef, ep, nf) so the defect line can be compared with the top-ranked lines.
Writes storage/research/http_class_improvement/diagnosis_spectra.json. Never runs on port 8001.
"""
import asyncio
import json
import math
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/backend/src"))
import httpx                                                                       # noqa: E402
from replaysmith.engine.validation.bugs import BUGS                                # noqa: E402
from replaysmith.engine.validation.replay_check import WorkspaceProcessEnvironment  # noqa: E402
from replaysmith.engine.validation.workspace import build_agent_workspace           # noqa: E402

A = {"email": "alice@example.com", "password": "AlicePassword123!"}
B = {"email": "bob@example.com", "password": "BobPassword123!"}
CO = {"shipping_address": "1 Test Road", "payment_method": "credit_card"}


async def login(c, who):
    r = await c.post("/api/v1/auth/login", json=who)
    c.headers["Authorization"] = "Bearer " + r.json()["data"]["access_token"]


async def add(c, pid, q): return await c.post("/api/v1/cart/items", json={"product_id": pid, "quantity": q})
async def checkout(c): return await c.post("/api/v1/checkout", json=CO)


def scenarios(bug_id: str) -> dict:                       # copied verbatim from run_pipeline_bug.py (evaluator-only script)
    if bug_id == "BUG-002":
        async def f_a(c): await login(c, A); return (await add(c, 5, 1)).status_code == 400
        async def f_b(c): await login(c, B); return (await add(c, 3, 10)).status_code == 400
        async def p_login(c): r = await c.post("/api/v1/auth/login", json=A); return r.status_code != 200
        async def p_catalog(c): return (await c.get("/api/v1/products")).status_code != 200
        async def p_cart(c): await login(c, A); await add(c, 2, 2); return (await c.get("/api/v1/cart")).status_code != 200
        async def p_checkout(c): await login(c, A); await add(c, 1, 1); return (await checkout(c)).status_code >= 400
        async def p_overask(c): await login(c, A); return (await add(c, 3, 11)).status_code != 400
        async def p_coupon(c):
            await login(c, B); await add(c, 1, 1); await add(c, 2, 1)
            await c.post("/api/v1/cart/apply-coupon", json={"code": "WELCOME10"}); return (await checkout(c)).status_code >= 400
        passing = dict(login=p_login, catalog=p_catalog, cart=p_cart, checkout=p_checkout, overask=p_overask, coupon=p_coupon)
        return {"failing": {"fail_a": f_a, "fail_b": f_b}, "passing": passing}
    async def f_a(c): await login(c, A); await add(c, 3, 5); await checkout(c); return (await add(c, 3, 1)).status_code == 400
    async def f_b(c): await login(c, B); await add(c, 3, 4); await checkout(c); return (await add(c, 3, 6)).status_code == 400
    async def p_login(c): r = await c.post("/api/v1/auth/login", json=A); return r.status_code != 200
    async def p_catalog(c): return (await c.get("/api/v1/products")).status_code != 200
    async def p_cart(c): await login(c, A); await add(c, 2, 2); return (await c.get("/api/v1/cart")).status_code != 200
    async def p_checkout(c): await login(c, A); await add(c, 1, 1); return (await checkout(c)).status_code >= 400
    async def p_other(c): await login(c, A); await add(c, 1, 1); await checkout(c); return (await add(c, 2, 1)).status_code != 200
    async def p_coupon(c):
        await login(c, B); await add(c, 1, 1); await add(c, 2, 1)
        await c.post("/api/v1/cart/apply-coupon", json={"code": "WELCOME10"}); return (await checkout(c)).status_code >= 400
    return {"failing": {"fail_a": f_a, "fail_b": f_b}, "passing": dict(login=p_login, catalog=p_catalog, cart=p_cart, checkout=p_checkout, other=p_other, coupon=p_coupon)}


async def spectra(bug_id: str) -> dict:
    from replaysmith.engine.localization.collector.coverage_collector import CoverageCollector
    from replaysmith.engine.localization.collector.execution_adapter import TargetCoverageAdapter
    bug = BUGS[bug_id]
    tmp = Path(tempfile.mkdtemp(prefix="diag_"))
    ws = tmp / "buggy"
    build_agent_workspace(ws, bug_patch=(ROOT / bug.inject_patch) if bug.inject_patch else None)
    env = WorkspaceProcessEnvironment(ws, 8041, force_bug_mode=False)
    base = await env.start(bug_mode=False)
    col = CoverageCollector()
    ad = TargetCoverageAdapter(base_url=base, collector=col)
    scen, per = scenarios(bug_id), {}
    try:
        assert await env.wait_ready(40)
        for kind in ("failing", "passing"):
            for name, fn in scen[kind].items():
                await env.reset_state()
                ad.start_coverage(session_id=f"s_{name}")
                async with httpx.AsyncClient(base_url=base, timeout=15.0) as c:
                    failed = await fn(c)
                raw = ad.stop_coverage(session_id=f"s_{name}").get("data", {})
                assert (kind == "failing") == failed, (name, failed)
                files = {}
                for f, lines in (raw.get("files") or raw).items():
                    n = col.normalize_file_path(f)
                    if "demo_shop/services/" in n or "demo_shop/api" in n:
                        files[n] = sorted(set(lines))
                per[name] = {"kind": kind, "files": files}
    finally:
        await env.stop()
    src_file = {"BUG-002": "demo_shop/services/cart_service.py", "BUG-003": "demo_shop/services/checkout_service.py"}[bug_id]
    defect_line = {"BUG-002": 78, "BUG-003": 188}[bug_id]
    fails = [n for n, v in per.items() if v["kind"] == "failing"]
    passes = [n for n, v in per.items() if v["kind"] == "passing"]
    allk = {(f, l) for v in per.values() for f, ls in v["files"].items() for l in ls}
    rows = []
    for f, l in allk:
        ef = sum(1 for n in fails if l in per[n]["files"].get(f, []))
        ep = sum(1 for n in passes if l in per[n]["files"].get(f, []))
        nf = len(fails) - ef
        sc = ef / math.sqrt((ef + nf) * (ef + ep)) if ef else 0.0
        rows.append({"file": f, "line": l, "ef": ef, "ep": ep, "nf": nf, "ochiai": round(sc, 6)})
    rows.sort(key=lambda r: (-r["ochiai"], -r["ef"], r["ep"], r["file"], r["line"]))
    d = next((r for r in rows if r["file"] == src_file and r["line"] == defect_line), None)
    shutil.rmtree(tmp, ignore_errors=True)
    return {"bug": bug_id, "failing": fails, "passing": passes, "defect": {"file": src_file, "line": defect_line, "spectrum": d,
            "rank_among_all_lines": (rows.index(d) + 1) if d else None, "n_lines_covered": len(rows)}, "top10": rows[:10],
            "defect_file_ids": [{"line": r["line"], "ef": r["ef"], "ep": r["ep"], "ochiai": r["ochiai"]} for r in rows if r["file"] == src_file and abs(r["line"] - defect_line) <= 3]}


def main():
    out = {}
    for b in ("BUG-002", "BUG-003"):
        out[b] = asyncio.run(spectra(b))
        print(b, "defect", out[b]["defect"]["spectrum"], "rank", out[b]["defect"]["rank_among_all_lines"], "top", out[b]["top10"][:3], flush=True)
    d = ROOT / "storage/research/http_class_improvement"
    d.mkdir(parents=True, exist_ok=True)
    (d / "diagnosis_spectra.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
