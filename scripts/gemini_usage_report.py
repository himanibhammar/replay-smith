"""Gemini usage report.   python -m scripts.gemini_usage_report [--experiment ID] [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--log-dir DIR] [--json]

Reads the instrumented log (logs/gemini_usage/api_usage.jsonl) and, SEPARATELY, the historical budget ledger (read-only, never reconstructed or
mixed in). Costs are locally computed from the frozen price entry and are not Google-verified. Never reads GEMINI_API_KEY.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/backend/src"))
from replaysmith.engine.budget import usage_log  # noqa: E402


def _day(s: str, end: bool = False) -> float:
    d = datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return d.timestamp() + (86400 if end else 0)


def filter_records(recs: List[Dict[str, Any]], experiment: Optional[str] = None, since: Optional[str] = None, until: Optional[str] = None) -> List[Dict[str, Any]]:
    out = recs
    if experiment:
        out = [r for r in out if r.get("experiment_id") == experiment]
    if since:
        out = [r for r in out if r.get("ts_epoch", 0) >= _day(since)]
    if until:
        out = [r for r in out if r.get("ts_epoch", 0) < _day(until, end=True)]
    return out


def historical_totals(ledger: Path) -> Dict[str, Any]:
    """Read-only totals of the pre-instrumentation budget ledger. Nothing here is imported into the instrumented log."""
    if not ledger.exists():
        return {"present": False, "label": usage_log.HISTORICAL_LABEL}
    rows = [json.loads(l) for l in ledger.read_text(encoding="utf-8").splitlines() if l.strip()]
    rec = [r for r in rows if r.get("kind") == "reconcile"]
    return {"present": True, "label": usage_log.HISTORICAL_LABEL, "reconciled_requests": len(rec), "input_tokens": sum(r.get("input_tokens", 0) for r in rec),
            "output_tokens": sum(r.get("output_tokens", 0) for r in rec), "cost_usd": round(sum(r.get("cost_usd", 0.0) for r in rec), 6),
            "cost_inr": round(sum(r.get("cost_inr", 0.0) for r in rec), 4), "by_purpose": {p: sum(1 for r in rec if r.get("purpose") == p) for p in sorted({r.get("purpose") for r in rec})}}


def _fmt(v: Any) -> str:
    return "null" if v is None else str(v)


def render(summary: Dict[str, Any], hist: Dict[str, Any], filters: Dict[str, Any]) -> str:
    t = summary["totals"]
    L = [f"Gemini usage report (instrumented requests only)   filters: {json.dumps({k: v for k, v in filters.items() if v}) or '{}'}",
         f"cost basis: {usage_log.COST_LABEL}", "",
         f"requests {t['requests']}  successful {t['ok']}  failed {t['failed']}",
         f"input (prompt) tokens      {_fmt(t['prompt_tokens'])}",
         f"completion tokens          {_fmt(t['completion_tokens'])}",
         f"thinking tokens            {_fmt(t['thinking_tokens'])}   (null = the provider did not report it separately)",
         f"total tokens               {_fmt(t['total_tokens'])}",
         f"unaccounted (total - prompt - completion)  {_fmt(t['unaccounted_tokens'])}",
         f"estimated cost             USD {_fmt(t['cost_usd'])}   INR {_fmt(t['cost_inr'])}   [{usage_log.COST_LABEL}]", ""]
    for title, key in (("by model", "by_model"), ("by experiment", "by_experiment"), ("by arm", "by_arm")):
        L.append(title)
        for k, v in summary[key].items():
            L.append(f"  {k:<28} req {v['requests']:<4} ok {v['ok']:<4} failed {v['failed']:<3} in {_fmt(v['prompt_tokens'])} out {_fmt(v['completion_tokens'])} think {_fmt(v['thinking_tokens'])} "
                     f"total {_fmt(v['total_tokens'])} unacc {_fmt(v['unaccounted_tokens'])} INR {_fmt(v['cost_inr'])}")
        if not summary[key]:
            L.append("  (none)")
    m = summary["missing_metadata"]
    L += ["", f"missing metadata (records with null): experiment_id {m['experiment_id']}, bug_id {m['bug_id']}, arm {m['arm']}", "",
          f"HISTORICAL budget ledger ({hist['label']}); NOT included above, never mixed:"]
    if hist.get("present"):
        L.append(f"  {hist['reconciled_requests']} reconciled requests, input {hist['input_tokens']}, output {hist['output_tokens']}, USD {hist['cost_usd']}, INR {hist['cost_inr']}  by purpose {hist['by_purpose']}")
    else:
        L.append("  (no historical ledger found)")
    return "\n".join(L)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--experiment")
    ap.add_argument("--since")
    ap.add_argument("--until")
    ap.add_argument("--log-dir", default=None)
    ap.add_argument("--ledger", default=str(ROOT / "storage/budget/ledger/ledger.jsonl"))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    lg = usage_log.UsageLogger(Path(a.log_dir) if a.log_dir else usage_log.default_log_dir())
    summary = usage_log.summarize(filter_records(lg.records(), a.experiment, a.since, a.until))
    hist = historical_totals(Path(a.ledger))
    print(json.dumps({"instrumented": summary, "historical_budget_ledger": hist}, indent=1) if a.json else render(summary, hist, {"experiment": a.experiment, "since": a.since, "until": a.until}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
