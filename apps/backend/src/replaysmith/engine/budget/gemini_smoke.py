"""Dry-run and the single metered smoke test for the Gemini upstream (Prompt 28).

    python -m replaysmith.engine.budget.gemini_smoke                 # DRY RUN (default): prints the request and the worst-case reservation
    python -m replaysmith.engine.budget.gemini_smoke --send --user-approved-in-chat    # ONE paid request, through the proxy

This process IS the budget proxy process: it reads GEMINI_API_KEY from its own environment, serves the proxy on loopback and
sends one request to it. It spawns no child processes, writes no request/response bodies to disk, and the ledger lives under
the gitignored ``storage/budget/ledger``. There is no retry: a failure is recorded and the run ends.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx

from replaysmith.engine.budget import BudgetLedger, BudgetManager, estimate_tokens
from replaysmith.engine.budget.config import GEMINI_MODEL, gemini_budget_config
from replaysmith.engine.budget.proxy import ProxyConfig, create_proxy_app
from replaysmith.engine.budget.redaction import SecretScrubber
from replaysmith.engine.budget.serving import ThreadedServer
from replaysmith.engine.budget.upstreams import GeminiUpstream, NotConfigured
from replaysmith.engine.validation.ground_truth import repo_root_from

PROMPT = "Reply with the single word: ok"
MAX_TOKENS = 256
TOKEN = "smoke-local-proxy-token"
LEDGER_DIR = "storage/budget/ledger"


def smoke_payload() -> dict:
    return {"model": GEMINI_MODEL, "messages": [{"role": "user", "content": PROMPT}], "max_tokens": MAX_TOKENS}


def dry_run(root: Path) -> dict:
    cfg = gemini_budget_config()
    up = GeminiUpstream(cfg, GEMINI_MODEL, require_key=False)
    payload = smoke_payload()
    est_in = estimate_tokens(json.dumps({"m": payload["messages"], "t": None}, ensure_ascii=False))
    price = cfg.price_for(GEMINI_MODEL)
    usd = (est_in * price.input_usd_per_mtok + (MAX_TOKENS + up.thinking_reserve_tokens) * price.output_usd_per_mtok) / 1e6
    st = BudgetLedger(root / LEDGER_DIR).state()
    return {"would_send": up.describe_request(payload), "estimated_input_tokens": est_in,
            "worst_case_output_plus_thinking_tokens": MAX_TOKENS + up.thinking_reserve_tokens,
            "worst_case_reservation_usd": round(usd, 8), "worst_case_reservation_inr": round(usd * cfg.fx.usd_to_inr, 6),
            "smoke_allocation_inr": cfg.allocations_inr["smoke"], "ledger_spent_inr_so_far": st.spent_inr,
            "price_valid_until": price.valid_until, "key_present_in_this_process": False}


def send_once(root: Path) -> dict:
    import os
    cfg = gemini_budget_config()
    up = GeminiUpstream(cfg, GEMINI_MODEL)                               # NotConfigured without key / verified prices
    scr = SecretScrubber([os.environ["GEMINI_API_KEY"]])
    ledger = BudgetLedger(root / LEDGER_DIR)
    mgr = BudgetManager(ledger, cfg, scrubber=scr)
    app = create_proxy_app(mgr, up, ProxyConfig(token=TOKEN, max_tokens_ceiling=MAX_TOKENS, max_requests=1,
                                                request_deadline_seconds=60.0, purpose="smoke"), scrubber=scr)
    with ThreadedServer(app) as srv, httpx.Client(base_url=srv.url, timeout=90) as c:
        r = c.post("/v1/chat/completions", json=smoke_payload(), headers={"Authorization": f"Bearer {TOKEN}"})
    try:
        body = r.json()
    except ValueError:
        body = {"raw": scr.scrub(r.text)[:300]}
    entries = [e for e in ledger.read_entries()][-3:]
    st = ledger.state()
    return {"http_status": r.status_code, "response": json.loads(scr.scrub(json.dumps(body))),
            "ledger_entries_tail": entries, "spent_inr": st.spent_inr, "reserved_inr": st.reserved_inr}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--send", action="store_true")
    ap.add_argument("--user-approved-in-chat", action="store_true")
    a = ap.parse_args(argv)
    root = repo_root_from()
    if not a.send:
        print(json.dumps(dry_run(root), indent=2))
        return 0
    if not a.user_approved_in_chat:
        print("Refusing: --send requires --user-approved-in-chat (only after the user typed 'approved').", file=sys.stderr)
        return 2
    try:
        out = send_once(root)
    except NotConfigured as e:
        print(f"NOT SENT: {e}", file=sys.stderr)
        return 3
    print(json.dumps(out, indent=2))
    return 0 if out["http_status"] == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
