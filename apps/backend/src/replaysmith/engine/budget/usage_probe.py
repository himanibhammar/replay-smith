"""One controlled reasoning request to exercise the usage instrumentation (additive; does not touch gemini_smoke.py).

    python -m replaysmith.engine.budget.usage_probe                                    # DRY RUN (default): prints request, model, reservations
    python -m replaysmith.engine.budget.usage_probe --send --user-approved-in-chat     # ONE paid request, only after the user typed 'approved'

Same shape as the smoke test: this process IS the budget proxy process, so the upstream adapter (the only reader of the credential) loads it from the process environment and this module sends one
request through the proxy and budget manager. Refuses to run when the worst-case reservation is not strictly below INR 0.50. The request is
logged by the instrumentation at the upstream boundary (logs/gemini_usage/), attributed through the runner registration hook with
experiment_id "usage-probe" (bug and arm stay null). No retry. Bodies are never stored.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx

from replaysmith.engine.budget import BudgetLedger, BudgetManager, estimate_tokens, usage_log
from replaysmith.engine.budget.config import GEMINI_MODEL, gemini_budget_config
from replaysmith.engine.budget.proxy import ProxyConfig, create_proxy_app
from replaysmith.engine.budget.redaction import SecretScrubber
from replaysmith.engine.budget.serving import ThreadedServer
from replaysmith.engine.budget.upstreams import GeminiUpstream, NotConfigured
from replaysmith.engine.validation.ground_truth import repo_root_from

PROMPT = "What is 17 multiplied by 23? Work it out step by step, then give the final answer."
MAX_TOKENS = 256
THINKING_RESERVE = 1024
MAX_RESERVATION_INR = 0.50
TOKEN = "usage-probe-local-proxy-token"
LEDGER_DIR = "storage/budget/ledger"
EXPERIMENT_ID = "usage-probe"


def probe_payload() -> dict:
    return {"model": GEMINI_MODEL, "messages": [{"role": "user", "content": PROMPT}], "max_tokens": MAX_TOKENS}


def dry_run(root: Path) -> dict:
    cfg = gemini_budget_config()
    up = GeminiUpstream(cfg, GEMINI_MODEL, require_key=False, thinking_reserve_tokens=THINKING_RESERVE)
    payload = probe_payload()
    est_in = estimate_tokens(json.dumps({"m": payload["messages"], "t": None}, ensure_ascii=False))
    price = cfg.price_for(GEMINI_MODEL)
    out_reserved = MAX_TOKENS + THINKING_RESERVE
    usd = (est_in * price.input_usd_per_mtok + out_reserved * price.output_usd_per_mtok) / 1e6
    inr = usd * cfg.fx.usd_to_inr
    st = BudgetLedger(root / LEDGER_DIR).state()
    return {"would_send": up.describe_request(payload), "model": GEMINI_MODEL, "max_input_reservation_tokens": est_in,
            "max_output_reservation_tokens": out_reserved, "of_which_max_tokens": MAX_TOKENS, "of_which_thinking_reserve": THINKING_RESERVE,
            "worst_case_reservation_usd": round(usd, 8), "worst_case_reservation_inr": round(inr, 6), "limit_inr": MAX_RESERVATION_INR,
            "below_limit": inr < MAX_RESERVATION_INR, "cost_label": usage_log.COST_LABEL, "ledger_spent_inr_so_far": st.spent_inr,
            "price_valid_until": price.valid_until, "key_present_in_this_process": False,
            "attribution": {"experiment_id": EXPERIMENT_ID, "bug_id": None, "arm": None}}


def send_once(root: Path) -> dict:
    info = dry_run(root)
    if not info["below_limit"]:
        raise SystemExit(f"Refusing: worst-case reservation INR {info['worst_case_reservation_inr']} is not below INR {MAX_RESERVATION_INR}.")
    cfg = gemini_budget_config()
    up = GeminiUpstream(cfg, GEMINI_MODEL, thinking_reserve_tokens=THINKING_RESERVE)          # NotConfigured without key / verified prices
    scr = SecretScrubber([up._key])
    ledger = BudgetLedger(root / LEDGER_DIR)
    mgr = BudgetManager(ledger, cfg, scrubber=scr)
    app = create_proxy_app(mgr, up, ProxyConfig(token=TOKEN, max_tokens_ceiling=MAX_TOKENS, max_requests=1, request_deadline_seconds=60.0,
                                                purpose="smoke"), scrubber=scr)
    usage_log.register_run(EXPERIMENT_ID)
    try:
        with ThreadedServer(app) as srv, httpx.Client(base_url=srv.url, timeout=90) as c:
            r = c.post("/v1/chat/completions", json=probe_payload(), headers={"Authorization": f"Bearer {TOKEN}"})
    finally:
        usage_log.clear_run()
    try:
        body = r.json()
    except ValueError:
        body = {"raw": scr.scrub(r.text)[:300]}
    st = ledger.state()
    rec = (usage_log.UsageLogger().records() or [None])[-1]
    return {"http_status": r.status_code, "response": json.loads(scr.scrub(json.dumps(body))), "ledger_entries_tail": list(ledger.read_entries())[-3:],
            "spent_inr": st.spent_inr, "reserved_inr": st.reserved_inr, "usage_record": rec}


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
        print("Refusing: --send requires --user-approved-in-chat (only after the user typed 'approved' for THIS request).", file=sys.stderr)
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
