"""Read-only Budget and Experiment panel data. Reads the v4 freeze file and the protocol document; never a key, never a ledger writer."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone

from replaysmith.workspace_api.config import ROOT

FREEZE = "docs/research/ablation_freeze_2026-12-18_v4.json"
PROTOCOL = "docs/research/REPAIR_ABLATION_PROTOCOL.md"
REHEARSAL = "storage/rehearsal/rh1/driver_summary.json"
LEDGER = "storage/budget/ledger"


def _meta(p):
    b = p.read_bytes()
    return {"path": p.relative_to(ROOT).as_posix(), "sha256_short": hashlib.sha256(b).hexdigest()[:12],
            "mtime": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")}


def _plan_rows(text: str) -> list[dict]:
    rows = []
    for line in text.splitlines():
        c = [x.strip().strip("*") for x in line.strip().strip("|").split("|")]
        if len(c) == 7 and c[0] in ("primary", "secondary", "both") and c[1].isdigit():
            rows.append({"study": c[0], "attempts": int(c[1]), "max_requests": c[2], "per_attempt": c[3], "worst_case": c[4], "allocation": c[5].replace("`", ""), "fits": c[6] == "yes"})
    return rows


def panel() -> dict:
    out: dict = {"available": False, "no_key_displayed": True, "model_calls_made": 0}
    fp, pp = ROOT / FREEZE, ROOT / PROTOCOL
    if fp.is_file():
        f = json.loads(fp.read_text(encoding="utf-8"))
        out.update(available=True, freeze={"version": f.get("freeze_version"), "supersedes": f.get("supersedes"), "source": _meta(fp), "policy_version": f.get("policy", {}).get("version"),
                   "policy_sha256_short": str(f.get("policy", {}).get("sha256", ""))[:12], "experiment_code_sealed": f.get("experiment_code_sealed"),
                   "aider_version": f.get("aider", {}).get("version"), "edit_format": f.get("aider", {}).get("edit_format"), "validation_mode": f.get("validation_mode"),
                   "spec_packages": len(f.get("spec_packages", {})), "run_order_seed": f.get("run_order", {}).get("seed")},
                   studies={k: {kk: v.get(kk) for kk in ("label", "max_iterations", "feedback", "arms", "k", "purpose_tag", "inferential", "requires_primary")} for k, v in f.get("studies", {}).items()})
    if pp.is_file():
        out["plan_costs"] = {"rows": _plan_rows(pp.read_text(encoding="utf-8")), "source": _meta(pp),
                             "basis": "Estimates from the verified price entry, not measurements. Cap INR 200; allocations 140 / 30 / 10 / 20."}
    rp = ROOT / REHEARSAL
    if rp.is_file():
        s = json.loads(rp.read_text(encoding="utf-8"))
        out["rehearsal"] = {"label": "mock rehearsal, plumbing only", "plumbing_only": True, "experiment": s.get("experiment"), "n_runs": (s.get("C_result") or {}).get("n_runs"), "source": _meta(rp)}
    lp = ROOT / LEDGER
    out["ledger"] = {"path": LEDGER, "entries": len([p for p in lp.glob("*.jsonl")]) if lp.is_dir() else 0, "note": "The real project ledger has no spend: no paid request has been made."}
    out["preflight"] = {"verdict": "NO-GO expected until GEMINI_API_KEY is set and billing is decided", "how_to_refresh": "powershell -File scripts\\preflight_real_run.ps1",
                        "note": "The UI does not run the preflight and never inspects the key."}
    return out
