"""Drive the demo through the workspace API exactly as the /demo page does (no browser) and print a timing table. No model request: the paid mode is never used.

    python scripts/demo_rehearsal_api.py [--base http://127.0.0.1:8100] [--only stored,live_replay,mock] [--fallback-base http://127.0.0.1:8141]

``--fallback-base`` points at a second API whose environment has no Docker on PATH: a live request there must be refused with a stored-run fallback and a banner."""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

EXPECT = {                                                    # mode -> {stage: allowed sources}
    "stored": {"repair": {"stored"}, "validate": {"stored"}, "replay": {"stored"}, "har": {"fixture"}},
    "live_replay": {"replay": {"live"}, "repair": {"stored"}, "validate": {"stored"}, "har": {"fixture"}},
    "mock": {"replay": {"live"}, "repair": {"mock"}, "validate": {"mock"}, "har": {"fixture"}},
}


def call(base: str, method: str, path: str, body=None):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def drive(base: str, scenario: str, mode: str, timeout: float = 600.0) -> dict:
    t0 = time.monotonic()
    code, r = call(base, "POST", "/api/ui/demo/runs", {"scenario": scenario, "mode": mode})
    out = {"scenario": scenario, "mode": mode, "post": code}
    if code == 409:
        d = r.get("detail", {})
        out["refused"] = d.get("reasons")
        rid = d.get("fallback_run_id")
    else:
        rid = r.get("id")
    if not rid:
        out["error"] = r
        return out
    while time.monotonic() - t0 < timeout:
        c, v = call(base, "GET", f"/api/ui/demo/runs/{rid}")
        if c == 200 and not v["running"] and (v["final_state"] or v["status"] in ("failed", "failed_live")):
            break
        time.sleep(1.0)
    out.update(run_id=rid, wall=round(time.monotonic() - t0, 1), final_state=v.get("final_state"), mode_actual=v.get("mode"), banner=(v.get("banner") or {}).get("text"),
               fallback_reason=v.get("fallback_reason"), stages={s["id"]: (s["status"], s["source"], s.get("seconds")) for s in v["stages"]})
    return out


def check_badges(res: dict) -> list:
    bad = []
    want = EXPECT.get(res.get("mode_actual") or res["mode"], {})
    for stage, allowed in want.items():
        st = res["stages"].get(stage)
        if not st or st[1] not in allowed:
            bad.append(f"{stage}: {st[1] if st else 'missing'} not in {sorted(allowed)}")
    if res["mode"] != "mock" and any(s[1] == "mock" for s in res["stages"].values()):
        bad.append("a MOCK badge on a non-mock run")
    if res["mode"] in ("stored", "live_replay") and res["stages"].get("repair", ("", ""))[1] == "live":
        bad.append("a stored repair is labelled LIVE")
    return bad


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8100")
    ap.add_argument("--only", default="stored,live_replay,mock")
    ap.add_argument("--fallback-base")
    a = ap.parse_args()
    order = [("hb002", m) for m in a.only.split(",") if m] + [("hb004", "stored")]
    rows, problems = [], []
    for scenario, mode in order:
        res = drive(a.base, scenario, mode)
        rows.append(res)
        if res.get("final_state") != "AWAITING_HUMAN_APPROVAL":
            problems.append(f"{scenario}/{mode}: final state {res.get('final_state')} {res.get('error', '')}")
            continue
        problems += [f"{scenario}/{mode}: {b}" for b in check_badges(res)]
    print(f"\n{'scenario':9}{'mode':13}{'total s':>8}  " + "  ".join(f"{s[:8]:>8}" for s in ("setup", "har", "detect", "replay", "minimize", "analysis", "evidence", "repair", "validate", "pr_package", "final")))
    for r in rows:
        if "stages" not in r:
            print(r["scenario"], r["mode"], "FAILED", r)
            continue
        print(f"{r['scenario']:9}{r['mode']:13}{r['wall']:>8}  " + "  ".join(f"{(r['stages'].get(s) or ('', '', None))[2] if (r['stages'].get(s) or ('', '', None))[2] is not None else '-':>8}" for s in ("setup", "har", "detect", "replay", "minimize", "analysis", "evidence", "repair", "validate", "pr_package", "final")))
    print("\nbadges per stage (source):")
    for r in rows:
        if "stages" in r:
            print(f"  {r['scenario']}/{r['mode']}: " + ", ".join(f"{k}={v[1]}" for k, v in r["stages"].items()))
    if a.fallback_base:
        print("\nFallback: a live request against an API with no Docker on PATH")
        res = drive(a.fallback_base, "hb002", "live_replay")
        ok = bool(res.get("refused")) and res.get("final_state") == "AWAITING_HUMAN_APPROVAL" and (res.get("banner") or "").startswith("STORED RESULT") and res.get("mode_actual") == "stored"
        print(f"  POST status {res['post']}; refused: {res.get('refused')}; banner: {res.get('banner')!r}; opened a stored run: {res.get('mode_actual') == 'stored'}; final: {res.get('final_state')}")
        if not ok:
            problems.append("fallback did not behave as designed: " + json.dumps(res)[:300])
        again = drive(a.fallback_base, "hb002", "stored")
        print(f"  'Replay stored run' afterwards: final {again.get('final_state')} in {again.get('wall')} s")
        if again.get("final_state") != "AWAITING_HUMAN_APPROVAL":
            problems.append("Replay stored run failed after the fallback")
    print("\nRESULT:", "PASS" if not problems else "PROBLEMS")
    for p in problems:
        print("  -", p)
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
