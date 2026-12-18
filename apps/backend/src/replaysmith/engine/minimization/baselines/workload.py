"""Seeded DemoShop workload generator for the minimization comparison.

A workflow is a list of *steps* (method, path template, body, ``needs``) that is EXECUTED against a live buggy DemoShop
so that every response in the resulting HAR is genuine. Each workflow contains the BUG-001 trigger sequence
(login, create cart, add items worth >= 1000, apply FLAT200, checkout) at randomized positions, interleaved with
irrelevant requests and irrelevant (net-zero) state changes:

* reads (products, product detail, cart, coupons, orders, profile)               -> removable alone
* coupon validation                                                                 -> removable alone
* a replaced coupon (apply WELCOME10 before FLAT200)                               -> removable alone
* add-then-delete item pairs (the delete uses the id returned by the add)           -> removable only TOGETHER
* add, patch quantity, delete chains (ids flow add -> patch -> delete)              -> removable only TOGETHER

The structural failure hash includes the cart subtotal, so essential items are never padded or changed by noise.
``needs`` records the generator's ground-truth explicit dependencies (token and item ids); it is used only by the
evaluator to count dependency-violating candidates, never by any algorithm.
"""
from __future__ import annotations

import datetime as dt
import json
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

RECORDED_HOST = "http://localhost:8001"
PASSWORD = "AlicePassword123!"
API = "/api/v1"
# heavy items (>= 1000 each, so the FLAT200 minimum purchase is met) and cheap items used as irrelevant state changes
ESSENTIAL_SETS = [[(1, 1)], [(1, 1), (4, 1)], [(3, 1)], [(1, 2)], [(2, 2)], [(1, 1), (2, 1)], [(2, 1), (4, 3)], [(2, 1), (1, 1), (4, 1)]]
NOISE_PRODUCTS = [2, 4]                                                # mouse (500), desk mat (200)
LENGTH_BANDS = {"short": (15, 29), "medium": (30, 44), "long": (45, 60)}


@dataclass
class Step:
    key: str                                  # unique within the workflow, e.g. "login", "add_noise_0"
    method: str
    path: str                                 # may contain {ref:<key>} to be filled from an earlier response's data.id
    body: Optional[dict] = None
    auth: bool = True
    role: str = "noise"                       # login | essential | noise | trigger | symptom
    needs: List[str] = field(default_factory=list)
    group: Optional[str] = None               # steps of the same noise unit


def _ref(key: str) -> str:
    return "{ref:%s}" % key


def build_steps(seed: int, band: str) -> List[Step]:
    rng = random.Random(seed)
    lo, hi = LENGTH_BANDS[band]
    target_len = rng.randint(lo, hi)
    ess = rng.choice(ESSENTIAL_SETS)
    steps: List[Step] = [Step("login", "POST", f"{API}/auth/login", {"email": "alice@example.com", "password": PASSWORD}, auth=False, role="login")]
    cart = Step("cart", "POST", f"{API}/cart", role="essential", needs=["login"])
    adds = [Step(f"add_essential_{i}", "POST", f"{API}/cart/items", {"product_id": pid, "quantity": q}, role="essential", needs=["login"]) for i, (pid, q) in enumerate(ess)]
    trigger = Step("apply_flat200", "POST", f"{API}/cart/apply-coupon", {"code": "FLAT200"}, role="trigger", needs=["login"])
    symptom = Step("checkout", "POST", f"{API}/checkout", {"shipping_address": f"{rng.randint(1, 999)} Test Lane", "payment_method": rng.choice(["credit_card", "debit_card"])}, role="symptom", needs=["login"])
    fixed = 1 + 1 + len(adds) + 2                                           # login, cart, adds, trigger, symptom
    # noise products must differ from the essential ones (adding an existing product merges into its line and would make
    # a later delete remove an essential item); the laptop (stock 1) is the fallback when nothing else is free.
    ess_products = {pid for pid, _ in ess}
    pool_products = [p for p in NOISE_PRODUCTS if p not in ess_products] or [5]
    units: List[tuple] = []                                                 # (placement, [steps])
    total = fixed
    n = 0
    while total < target_len:
        kind = rng.choice(["read", "read", "read", "validate", "cartread", "pair", "pair", "chain", "welcome"])
        k = f"n{n}"; n += 1
        qty = lambda hi_: 1 if pool_products == [5] else rng.randint(1, hi_)
        if kind == "read":
            path = rng.choice([f"{API}/products", f"{API}/products/{rng.randint(1, 5)}", f"{API}/coupons", f"{API}/orders", f"{API}/auth/me"])
            u, where = [Step(f"read_{k}", "GET", path, role="noise", needs=["login"], group=k)], "pre"
        elif kind == "validate":
            u, where = [Step(f"validate_{k}", "POST", f"{API}/coupons/validate", {"code": rng.choice(["FLAT200", "WELCOME10", "SUPER50"]), "subtotal": str(rng.choice([1000, 1200, 1500, 2000]))}, role="noise", needs=["login"], group=k)], "pre"
        elif kind == "cartread":
            u, where = [Step(f"cartread_{k}", "GET", f"{API}/cart", role="noise", needs=["login"], group=k)], "cart"
        elif kind == "welcome":
            u, where = [Step(f"welcome_{k}", "POST", f"{API}/cart/apply-coupon", {"code": "WELCOME10"}, role="noise", needs=["login"], group=k)], "post"
        elif kind == "pair":
            a = Step(f"add_{k}", "POST", f"{API}/cart/items", {"product_id": rng.choice(pool_products), "quantity": qty(2)}, role="noise", needs=["login"], group=k)
            u, where = [a, Step(f"del_{k}", "DELETE", f"{API}/cart/items/{_ref(a.key)}", role="noise", needs=["login", a.key], group=k)], "cart"
        else:
            a = Step(f"add_{k}", "POST", f"{API}/cart/items", {"product_id": rng.choice(pool_products), "quantity": 1}, role="noise", needs=["login"], group=k)
            pq = 1 if pool_products == [5] else rng.randint(2, 3)
            pt = Step(f"patch_{k}", "PATCH", f"{API}/cart/items/{_ref(a.key)}", {"quantity": pq}, role="noise", needs=["login", a.key], group=k)
            u, where = [a, pt, Step(f"del_{k}", "DELETE", f"{API}/cart/items/{_ref(a.key)}", role="noise", needs=["login", a.key], group=k)], "cart"
        if total + len(u) > hi:
            continue
        units.append((where, u))
        total += len(u)
    pre = [u for w, u in units if w == "pre"]
    cart_units = [u for w, u in units if w == "cart"]
    post = [u for w, u in units if w == "post"]
    rng.shuffle(pre); rng.shuffle(cart_units); rng.shuffle(post)
    seq: List[Step] = [steps[0]]
    for u in pre[: len(pre) // 2]:
        seq += u
    seq.append(cart)
    # essentials stay in order; cart-dependent noise units are interleaved among them at random positions
    items: List[List[Step]] = [[a] for a in adds] + cart_units
    rng.shuffle(items)
    ess_order = iter([[a] for a in adds])
    for it in items:
        seq += next(ess_order) if (len(it) == 1 and it[0].role == "essential") else it
    for u in pre[len(pre) // 2:]:
        seq += u
    for u in post:                                                          # replaced coupon, after the cart holds >= 1000
        seq += u
    seq += [trigger, symptom]
    return seq


def record(base_url: str, steps: List[Step], out: Path, creator: str = "replaysmith-minimization-workload") -> Dict[str, Any]:
    """Execute the steps against the live app and write a real HAR. Returns statuses and failing index."""
    token: Optional[str] = None
    ids: Dict[str, Any] = {}
    entries, statuses = [], []
    with httpx.Client(base_url=base_url, timeout=30.0) as c:
        for st in steps:
            path = st.path
            while "{ref:" in path:
                a = path.index("{ref:"); b = path.index("}", a)
                path = path[:a] + str(ids[path[a + 5:b]]) + path[b + 1:]
            hdrs = {"Content-Type": "application/json"} if st.body is not None else {}
            if st.auth and token:
                hdrs["Authorization"] = f"Bearer {token}"
            body = json.dumps(st.body) if st.body is not None else None
            t0 = time.monotonic()
            started = dt.datetime.now(dt.timezone.utc).isoformat()
            r = c.request(st.method, path, headers=hdrs, content=body)
            ms = int((time.monotonic() - t0) * 1000)
            try:
                j = r.json(); d = j.get("data", j) if isinstance(j, dict) else {}
                if isinstance(d, dict) and d.get("access_token"):
                    token = d["access_token"]
                if st.method == "POST" and st.path.endswith("/cart/items") and isinstance(d, dict):
                    pid = (st.body or {}).get("product_id")
                    lines = [x for x in (d.get("items") or []) if x.get("product_id") == pid]
                    if lines:
                        ids[st.key] = lines[-1]["id"]                    # the line for the product just added
            except Exception:
                pass
            statuses.append(r.status_code)
            entries.append({
                "startedDateTime": started, "time": ms,
                "request": {"method": st.method, "url": RECORDED_HOST + path, "httpVersion": "HTTP/1.1",
                            "headers": [{"name": k, "value": v} for k, v in hdrs.items()], "queryString": [], "cookies": [],
                            "headersSize": -1, "bodySize": len(body or ""),
                            **({"postData": {"mimeType": "application/json", "text": body}} if body else {})},
                "response": {"status": r.status_code, "statusText": r.reason_phrase, "httpVersion": "HTTP/1.1",
                             "headers": [{"name": "Content-Type", "value": "application/json"}], "cookies": [],
                             "content": {"size": len(r.text), "mimeType": "application/json", "text": r.text},
                             "redirectURL": "", "headersSize": -1, "bodySize": len(r.text)},
                "cache": {}, "timings": {"send": 0, "wait": ms, "receive": 0}})
    out.write_text(json.dumps({"log": {"version": "1.2", "creator": {"name": creator, "version": "1.0"}, "entries": entries}}, indent=1), encoding="utf-8")
    return {"statuses": statuses}


def workload_meta(seed: int, band: str, steps: List[Step]) -> dict:
    return {"seed": seed, "band": band, "length": len(steps),
            "steps": [{"i": i, "key": s.key, "method": s.method, "role": s.role, "needs": s.needs, "group": s.group} for i, s in enumerate(steps)]}
