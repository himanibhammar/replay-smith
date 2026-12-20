"""Seeded workload generator for the v5 harder-bug candidates: workflows recorded from a live BUGGY demo-shop-l.

Each bug has a fixed essential sequence (prerequisites, trigger, symptom) at randomized positions among irrelevant requests.
Path ids come from earlier responses, so the HARs carry real value flows. The recorded host is http://localhost:8001 (the
only replay-authorised origin). Evaluator-side: sequential recording only; nothing here is read by an agent.

    python scripts/hb_workloads.py --per-bug 10 --out storage/research/v5/workloads
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import random
import shutil
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "backend" / "src"))
from replaysmith.engine.validation.runners import run_target                      # noqa: E402
from replaysmith.engine.validation.v5_registry import V5_BUGS                    # noqa: E402
from replaysmith.engine.validation.v5_workspace import build_v5_workspace        # noqa: E402

API = "/api/v1"
RECORDED_HOST = "http://localhost:8001"
PW = "AlicePassword123!"
KEYBOARD, MOUSE, MONITOR, DESKMAT, LAPTOP = 1, 2, 3, 4, 5


def S(key, method, path, body=None, role="noise", needs=("login",), auth=True, item=None, token_from=None):
    return {"key": key, "method": method, "path": path, "body": body, "role": role, "needs": list(needs), "auth": auth, "item": item, "token": token_from}


def reads(rng, n, tag):
    pool = [f"{API}/products", f"{API}/products/{KEYBOARD}", f"{API}/products/{MOUSE}", f"{API}/cart", f"{API}/orders", f"{API}/loyalty", f"{API}/shipping/quote", f"{API}/auth/me"]
    return [S(f"read_{tag}{i}", "GET", rng.choice(pool)) for i in range(n)]


def build(bug: str, seed: int):
    rng = random.Random(seed)
    login = S("login", "POST", f"{API}/auth/login", {"email": "alice@example.com", "password": PW}, role="login", needs=(), auth=False)
    units: list = []
    if bug == "HB-001":
        ess = [S("addkb", "POST", f"{API}/cart/items", {"product_id": KEYBOARD, "quantity": 1}, role="essential", item=KEYBOARD),
               S("addmouse", "POST", f"{API}/cart/items", {"product_id": MOUSE, "quantity": 1}, role="essential", item=MOUSE),
               S("coupon", "POST", f"{API}/cart/apply-coupon", {"code": "FLAT200"}, role="essential", needs=("login", "addkb", "addmouse")),
               S("dropkb", "DELETE", f"{API}/cart/items/{{ref:addkb}}", role="trigger", needs=("login", "addkb", "coupon")),
               S("checkout", "POST", f"{API}/checkout", role="symptom", needs=("login", "dropkb"))]
        if rng.random() < .6:
            units.append([S("adddesk", "POST", f"{API}/cart/items", {"product_id": DESKMAT, "quantity": 1}, item=DESKMAT)])
        if rng.random() < .5:
            units.append([S("ship", "PUT", f"{API}/cart/shipping", {"method": rng.choice(["standard", "express", "pickup"])}, needs=("login", "addkb"))])
    elif bug == "HB-002":
        qty = rng.randint(10, 18)
        ess = [S("addmouse", "POST", f"{API}/cart/items", {"product_id": MOUSE, "quantity": qty}, role="essential", item=MOUSE),
               S("order", "POST", f"{API}/checkout", role="essential", needs=("login", "addmouse")),
               S("cancel", "POST", f"{API}/orders/{{ref:order}}/cancel", role="trigger", needs=("login", "order")),
               S("again", "POST", f"{API}/cart/items", {"product_id": MOUSE, "quantity": 45}, role="symptom", needs=("login", "cancel"))]
        if rng.random() < .6:
            units.append([S("adddesk", "POST", f"{API}/cart/items", {"product_id": DESKMAT, "quantity": 1}, needs=("login", "order"), item=DESKMAT)])
    elif bug == "HB-003":
        ess = [S("addkb", "POST", f"{API}/cart/items", {"product_id": KEYBOARD, "quantity": 1}, role="essential", item=KEYBOARD),
               S("adddesk", "POST", f"{API}/cart/items", {"product_id": DESKMAT, "quantity": 1}, role="essential", item=DESKMAT),
               S("coupon", "POST", f"{API}/cart/apply-coupon", {"code": "FLAT200"}, role="trigger", needs=("login", "addkb", "adddesk")),
               S("checkout", "POST", f"{API}/checkout", role="symptom", needs=("login", "coupon"))]
        if rng.random() < .5:
            units.append([S("ship", "PUT", f"{API}/cart/shipping", {"method": rng.choice(["standard", "pickup"])}, needs=("login", "addkb"))])
    else:  # HB-004
        ess = [S("addkb", "POST", f"{API}/cart/items", {"product_id": KEYBOARD, "quantity": 1}, role="essential", item=KEYBOARD),
               S("coupon", "POST", f"{API}/cart/apply-coupon", {"code": "FLAT200"}, role="essential", needs=("login", "addkb")),
               S("refresh", "POST", f"{API}/auth/refresh", role="trigger", needs=("login", "coupon"), token_from="refresh"),
               S("checkout", "POST", f"{API}/checkout", role="symptom", needs=("login", "refresh"))]
        if rng.random() < .5:
            units.append([S("ship", "PUT", f"{API}/cart/shipping", {"method": rng.choice(["standard", "pickup"])}, needs=("login", "addkb"))])
    units += [[r] for r in reads(rng, rng.randint(2, 8), "r")]
    rng.shuffle(units)
    result = list(ess)
    for u in units:
        keys = [x["key"] for x in result]
        lo = max([keys.index(n) for n in u[0]["needs"] if n in keys] + [-1]) + 1
        hi = len(result) - 1                                       # strictly before the symptom, which stays last
        # state-changing noise must not reorder essentials; reads may go anywhere after login
        pos = rng.randint(lo, max(lo, hi))
        result[pos:pos] = u
    return [login] + result


def record(steps, base_url: str, out: Path):
    token, ids, entries, statuses = None, {}, [], []
    with httpx.Client(base_url=base_url, timeout=30.0) as c:
        for st in steps:
            path = st["path"]
            while "{ref:" in path:
                a = path.index("{ref:"); b = path.index("}", a)
                path = path[:a] + str(ids[path[a + 5:b]]) + path[b + 1:]
            hdrs = {"Content-Type": "application/json"} if st["body"] is not None else {}
            if st["auth"] and token:
                hdrs["Authorization"] = f"Bearer {token}"
            body = json.dumps(st["body"]) if st["body"] is not None else None
            t0 = time.monotonic(); started = dt.datetime.now(dt.timezone.utc).isoformat()
            r = c.request(st["method"], path, headers=hdrs, content=body)
            ms = int((time.monotonic() - t0) * 1000)
            try:
                d = r.json().get("data")
                if isinstance(d, dict) and d.get("access_token"):
                    token = d["access_token"]
                if st["item"] is not None and isinstance(d, dict):
                    ids[st["key"]] = next((i["id"] for i in d.get("items", []) if i.get("product_id") == st["item"]), None)
                elif st["method"] == "POST" and isinstance(d, dict) and "id" in d and not d.get("items") is None and st["key"] == "order":
                    ids[st["key"]] = d["id"]
                elif st["method"] == "POST" and isinstance(d, dict) and "id" in d:
                    ids[st["key"]] = d["id"]
            except Exception:
                pass
            statuses.append(r.status_code)
            entries.append({"startedDateTime": started, "time": ms,
                            "request": {"method": st["method"], "url": RECORDED_HOST + path, "httpVersion": "HTTP/1.1",
                                        "headers": [{"name": k, "value": v} for k, v in hdrs.items()], "queryString": [], "cookies": [], "headersSize": -1,
                                        "bodySize": len(body or ""), **({"postData": {"mimeType": "application/json", "text": body}} if body else {})},
                            "response": {"status": r.status_code, "statusText": r.reason_phrase, "httpVersion": "HTTP/1.1", "headers": [{"name": "Content-Type", "value": "application/json"}],
                                         "cookies": [], "content": {"size": len(r.text), "mimeType": "application/json", "text": r.text}, "redirectURL": "", "headersSize": -1, "bodySize": len(r.text)},
                            "cache": {}, "timings": {"send": 0, "wait": ms, "receive": 0}})
    out.write_text(json.dumps({"log": {"version": "1.2", "creator": {"name": "replaysmith-hb-workload", "version": "1.0"}, "entries": entries}}, indent=1), encoding="utf-8")
    return statuses


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="storage/research/v5/workloads")
    ap.add_argument("--per-bug", type=int, default=10)
    ap.add_argument("--seed-base", type=int, default=71000)
    ap.add_argument("--bug", action="append")
    a = ap.parse_args()
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    manifest = []
    for bi, bug in enumerate(V5_BUGS):
        if a.bug and bug not in a.bug:
            continue
        spec = V5_BUGS[bug]
        for i in range(a.per_bug):
            seed = a.seed_base + bi * 100 + i
            steps = build(bug, seed)
            ws = Path(tempfile.mkdtemp(prefix="hbw_")) / "w"
            build_v5_workspace(ws, ROOT, bug_patch=ROOT / spec.inject_patch, bug_id=bug)
            try:
                with run_target(ws, False) as url:
                    har = out / f"{bug}_w{i:02d}_seed{seed}.har"
                    st = record(steps, url, har)
            finally:
                shutil.rmtree(ws.parent, ignore_errors=True)
            fail_idx = [k for k, s in enumerate(st) if s >= 400]
            ok = fail_idx == [len(steps) - 1] and steps[-1]["role"] == "symptom"
            manifest.append({"bug": bug, "seed": seed, "har": har.name, "length": len(steps), "statuses_ok": ok, "failing_step": fail_idx,
                             "failing_status": st[fail_idx[0]] if fail_idx else None, "har_sha256": hashlib.sha256(har.read_bytes()).hexdigest(),
                             "steps": [{"i": k, "key": s["key"], "method": s["method"], "role": s["role"], "needs": s["needs"]} for k, s in enumerate(steps)]})
            print(f"{bug} seed {seed} len {len(steps):>2} fail at {fail_idx} ({st[fail_idx[0]] if fail_idx else '-'}) {'OK' if ok else 'BAD'}", flush=True)
    (out / "workloads.json").write_text(json.dumps({"workloads": manifest}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
