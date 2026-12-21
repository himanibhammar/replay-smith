"""READ-ONLY helper for freeze day: prints the official price page URL and the fields to record. Makes no network call, edits nothing,
reads no environment variable. The owner (or the agent, in chat) reads the page and records the values in the freeze input by hand."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "backend" / "src"))

from replaysmith.engine.budget.config import gemini_budget_config  # noqa: E402

MODEL = "gemini-3.8-flash"
FIELDS = ["input price USD per 1M tokens (Standard tier, text/image/video)", "output price USD per 1M tokens (INCLUDING thinking tokens)",
          "whether a separate thinking price exists", "introductory-pricing end date (expected 2026-12-31) and the price from 2027-01-01",
          "model id exactly as listed", "page fetch time (UTC) and the page URL you read",
          "USD->INR rate: source URL, rate, date (a published reference rate, not a card rate)"]


def main() -> int:
    cfg = gemini_budget_config()
    p, fx = cfg.price_for(MODEL), cfg.fx
    print("v5 freeze-day price helper (read-only; no network, no edits)\n")
    print("Official page to read: https://ai.google.dev/gemini-api/docs/pricing  (the entry in code cites https://aistudio.google.com/docs/pricing)\n")
    print("Currently configured entry (compare it with the page; do NOT edit it from this script):")
    if p:
        print(f"  {MODEL}: in ${p.input_usd_per_mtok}/M, out ${p.output_usd_per_mtok}/M, thinking ${p.thinking_usd_per_mtok}, verified_on {p.verified_on}, valid_until {p.valid_until}, status {p.status}")
        print(f"  source {p.price_source_url}")
    else:
        print("  (none)")
    print(f"  FX: {fx.usd_to_inr} INR/USD, verified_on {fx.verified_on}, status {fx.status}, source {fx.source_url}\n")
    print("Fields to record on freeze day:")
    for i, f in enumerate(FIELDS, 1):
        print(f"  {i}. {f}")
    print("\nIf anything differs from the configured entry: STOP, report it, and do not freeze until the owner decides.")
    print("Note: after 2026-12-31 the entry expires and the proxy refuses calls until a new dated entry is verified and a NEW freeze version is created.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
