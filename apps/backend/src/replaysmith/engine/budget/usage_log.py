"""Gemini usage instrumentation at the upstream boundary (additive module; hooked from ``GeminiUpstream.chat`` only).

One record per upstream call, appended to ``logs/gemini_usage/api_usage.jsonl`` (gitignored). Counts, identifiers and hashes only:
no API key, no Authorization header, no prompt, no completion. The raw ``usage`` object is kept as returned by the provider, reduced to its
numeric leaves (dotted paths), BEFORE any normalisation. A field the provider did not return stays ``null``; it never becomes 0.

Attribution (experiment id, bug id, arm) comes only from the runner through ``register_run`` / ``clear_run`` (never from model output).
The v4 runner and orchestrator are sealed and do not call it, so v4-style runs are logged as ``unattributed`` with null identifiers. v5 must
wire it (see docs/research/USAGE_LOGGING.md).

Costs are LOCALLY COMPUTED from the frozen price entry and are never Google-verified.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from replaysmith.engine.budget.config import BudgetConfig, gemini_budget_config
from replaysmith.engine.budget.manager import BudgetManager

SCHEMA = 1
COST_LABEL = "locally computed, not Google-verified"
HISTORICAL_LABEL = "pre-instrumentation; thinking tokens not recorded separately"
UNATTRIBUTED = "unattributed"
REGISTERED = "registered"
LOG_DIR_ENV = "REPLAYSMITH_USAGE_LOG_DIR"
_DEFAULT_REL = Path("logs") / "gemini_usage"


# ---- attribution (runner-provided) ---------------------------------------------------------------------------------------------------
_run_lock = threading.Lock()
_run: Dict[str, Optional[str]] = {}


def register_run(experiment_id: str, bug_id: Optional[str] = None, arm: Optional[str] = None) -> None:
    """Called by the RUNNER (never by model-controlled code) before the requests of one attempt. Runs are sequential, so one global slot."""
    with _run_lock:
        _run.clear()
        _run.update({"experiment_id": str(experiment_id), "bug_id": None if bug_id is None else str(bug_id), "arm": None if arm is None else str(arm)})


def clear_run() -> None:
    with _run_lock:
        _run.clear()


def current_run() -> Dict[str, Any]:
    with _run_lock:
        if not _run:
            return {"experiment_id": None, "bug_id": None, "arm": None, "attribution": UNATTRIBUTED}
        return {**_run, "attribution": REGISTERED}


# ---- usage reduction ---------------------------------------------------------------------------------------------------------------
def numeric_leaves(obj: Any, prefix: str = "") -> Dict[str, float]:
    """Numeric (int/float, not bool) leaves of a usage object as dotted paths. Strings, bools, nulls and lists of non-numbers are dropped."""
    out: Dict[str, float] = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(numeric_leaves(v, f"{prefix}{k}."))
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        out[prefix[:-1]] = obj
    return out


def _count(raw: Dict[str, float], *paths: str) -> Optional[int]:
    for p in paths:
        if p in raw:
            return int(raw[p])
    return None


def extract_counts(usage_raw: Optional[Dict[str, float]]) -> Dict[str, Optional[int]]:
    """Counts from the verbatim usage leaves. Absent -> None. ``thinking_tokens`` is only set when the provider reports it separately."""
    r = usage_raw or {}
    prompt = _count(r, "prompt_tokens", "promptTokenCount")
    completion = _count(r, "completion_tokens", "candidatesTokenCount")
    total = _count(r, "total_tokens", "totalTokenCount")
    thinking = _count(r, "completion_tokens_details.reasoning_tokens", "reasoning_tokens", "thoughtsTokenCount")
    unaccounted = (total - prompt - completion) if None not in (total, prompt, completion) else None
    return {"prompt_tokens": prompt, "completion_tokens": completion, "thinking_tokens": thinking, "total_tokens": total, "unaccounted_tokens": unaccounted}


def estimate_cost(config: BudgetConfig, model: str, counts: Dict[str, Optional[int]]) -> Dict[str, Any]:
    """Local cost with the frozen price entry (BudgetManager's own formula, no duplicated constants).

    Output-class tokens = max(completion, total - prompt) when total is present, else completion. Thinking tokens are priced as output (the
    pricing page says output includes thinking) and are never added on top of the completion count, so reasoning that the provider already
    counts inside ``completion_tokens`` is not double counted; reasoning reported outside it shows up as total - prompt - completion > 0.
    Missing prompt or output counts -> cost None (not 0)."""
    price = config.price_for(model)
    p, c, t = counts["prompt_tokens"], counts["completion_tokens"], counts["total_tokens"]
    if price is None or not price.is_usable() or not config.fx.is_usable() or p is None or (c is None and t is None):
        return {"cost_usd": None, "cost_inr": None, "output_class_tokens": None, "cost_label": COST_LABEL}
    out = max(c if c is not None else 0, (t - p) if t is not None else 0)
    usd = BudgetManager._cost_usd(None, price, p, out, 0)  # type: ignore[arg-type]  # the method does not use self
    return {"cost_usd": round(usd, 8), "cost_inr": round(usd * float(config.fx.usd_to_inr), 6), "output_class_tokens": out, "cost_label": COST_LABEL}


# ---- the logger ------------------------------------------------------------------------------------------------------------------------
def default_log_dir() -> Path:
    env = os.environ.get(LOG_DIR_ENV)
    if env:
        return Path(env)
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "demo-shop").is_dir() and (parent / "apps").is_dir():
            return parent / _DEFAULT_REL
    return Path.cwd() / _DEFAULT_REL


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8", newline="")
    for _ in range(40):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.025)
    tmp.unlink(missing_ok=True)


class UsageLogger:
    """Append-only JSONL plus regenerated summary files. Safe to use from the proxy's server thread."""

    def __init__(self, directory: Optional[Path] = None, config: Optional[BudgetConfig] = None) -> None:
        self.dir = Path(directory) if directory else default_log_dir()
        self.config = config
        self.path = self.dir / "api_usage.jsonl"
        self._lock = threading.Lock()
        self._ids: Optional[set] = None

    def _cfg(self) -> BudgetConfig:
        return self.config or gemini_budget_config()

    def _known_ids(self) -> set:
        if self._ids is None:
            self._ids = set()
            if self.path.exists():
                for line in self.path.read_text(encoding="utf-8").splitlines():
                    try:
                        self._ids.add(json.loads(line)["request_id"])
                    except (ValueError, KeyError):
                        continue
        return self._ids

    def record(self, *, model: str, endpoint_type: str, usage: Optional[Dict[str, Any]], latency_ms: float, status: str, http_status: Optional[int] = None,
               retry_number: int = 0, request_id: Optional[str] = None, prompt_sha256: Optional[str] = None, error_class: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Append one record; returns it, or None when ``request_id`` was already logged (duplicates are never written twice)."""
        raw = numeric_leaves(usage) if isinstance(usage, dict) else None
        counts = extract_counts(raw)
        rec: Dict[str, Any] = {
            "schema": SCHEMA, "request_id": request_id or uuid.uuid4().hex,
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "ts_epoch": round(time.time(), 3),
            **current_run(), "model": model, "endpoint_type": endpoint_type, "usage_raw": raw, **counts,
            "latency_ms": round(float(latency_ms), 1), "status": status, "http_status": http_status, "retry_number": int(retry_number),
            "error_class": error_class, "prompt_sha256": prompt_sha256, **estimate_cost(self._cfg(), model, counts),
        }
        with self._lock:
            ids = self._known_ids()
            if rec["request_id"] in ids:
                return None
            self.dir.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8", newline="") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
            ids.add(rec["request_id"])
        try:
            self.write_summary()
        except Exception:  # the summary is derived data; a failure must never lose or block a record
            pass
        return rec

    def records(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out

    def write_summary(self) -> Dict[str, Any]:
        s = summarize(self.records())
        self.dir.mkdir(parents=True, exist_ok=True)
        _atomic_write(self.dir / "usage_summary.json", json.dumps(s, indent=1, ensure_ascii=False))
        rows = [("scope", "key", "requests", "ok", "failed", "prompt_tokens", "completion_tokens", "thinking_tokens", "total_tokens", "unaccounted_tokens", "cost_usd", "cost_inr", "cost_label")]
        for scope, d in (("total", {"all": s["totals"]}), ("model", s["by_model"]), ("experiment", s["by_experiment"]), ("arm", s["by_arm"])):
            for key, v in d.items():
                rows.append((scope, key, v["requests"], v["ok"], v["failed"], v["prompt_tokens"], v["completion_tokens"], v["thinking_tokens"], v["total_tokens"],
                             v["unaccounted_tokens"], v["cost_usd"], v["cost_inr"], COST_LABEL))
        import io
        buf = io.StringIO()
        csv.writer(buf, lineterminator="\n").writerows(rows)
        _atomic_write(self.dir / "usage_summary.csv", buf.getvalue())
        return s


def summarize(records: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregates. A sum over fields that are all null stays null; None is never summed as 0."""
    def blank() -> Dict[str, Any]:
        return {"requests": 0, "ok": 0, "failed": 0, "prompt_tokens": None, "completion_tokens": None, "thinking_tokens": None, "total_tokens": None,
                "unaccounted_tokens": None, "cost_usd": None, "cost_inr": None, "missing_usage": 0}

    def add(acc: Dict[str, Any], r: Dict[str, Any]) -> None:
        acc["requests"] += 1
        acc["ok" if r.get("status") == "ok" else "failed"] += 1
        if r.get("total_tokens") is None and r.get("prompt_tokens") is None and r.get("completion_tokens") is None:
            acc["missing_usage"] += 1
        for k in ("prompt_tokens", "completion_tokens", "thinking_tokens", "total_tokens", "unaccounted_tokens", "cost_usd", "cost_inr"):
            if r.get(k) is not None:
                acc[k] = (acc[k] or 0) + r[k]

    recs = list(records)
    tot, by_model, by_exp, by_arm = blank(), {}, {}, {}
    missing = {"experiment_id": 0, "bug_id": 0, "arm": 0}
    for r in recs:
        add(tot, r)
        add(by_model.setdefault(r.get("model") or "null", blank()), r)
        add(by_exp.setdefault(r.get("experiment_id") or UNATTRIBUTED, blank()), r)
        add(by_arm.setdefault(r.get("arm") or UNATTRIBUTED, blank()), r)
        for k in missing:
            missing[k] += r.get(k) is None
    for d in (tot, *by_model.values(), *by_exp.values(), *by_arm.values()):
        for k in ("cost_usd", "cost_inr"):
            if d[k] is not None:
                d[k] = round(d[k], 6)
    return {"schema": SCHEMA, "cost_label": COST_LABEL, "totals": tot, "by_model": by_model, "by_experiment": by_exp, "by_arm": by_arm, "missing_metadata": missing}


def prompt_hash(payload: Dict[str, Any]) -> str:
    """Hash of the request messages (never stored)."""
    return hashlib.sha256(json.dumps(payload.get("messages"), sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


# ---- process default (used by GeminiUpstream) --------------------------------------------------------------------------------------------
_default: Optional[UsageLogger] = None
_default_lock = threading.Lock()


def get_default_logger() -> UsageLogger:
    global _default
    with _default_lock:
        if _default is None:
            _default = UsageLogger()
        return _default


def set_default_logger(logger: Optional[UsageLogger]) -> None:
    global _default
    with _default_lock:
        _default = logger
