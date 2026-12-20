"""v5 pilot mode (C0-only plan) and the fixed selection rule. Pure logic: no model, no network.

Selection rule (pre-registered in docs/research/PREREG_v5.md before any run): a candidate is ELIGIBLE iff its reference fix passed the
ValidationEngine and the held-out suite AND its C0 pilot acceptance is at most 3 of 4. Keep up to three eligible candidates, ordered by
lowest C0 pilot acceptance, then by candidate number. Fewer than two eligible means the main study is NOT run.
"""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Iterable

MAX_C0_ACCEPTED_FOR_ELIGIBILITY = 3
MAX_SELECTED = 3
MIN_ELIGIBLE = 2


def pilot_plan(bugs: Iterable[str], k_pilot: int, seed: int) -> list:
    """C0-only plan: [(bug, 'C0', attempt)] in a seeded random order (sequential execution)."""
    runs = [(b, "C0", a) for b in sorted(bugs) for a in range(1, k_pilot + 1)]
    random.Random(seed).shuffle(runs)
    return runs


def _candidate_number(bug: str) -> int:
    return int("".join(ch for ch in bug if ch.isdigit()) or 0)


def select_bugs(pilot: dict) -> dict:
    """pilot = {bug: {"reference_ok": bool, "c0_accepted": int, "n_valid": int}}; n_valid counts non-infrastructure attempts."""
    rows = []
    for bug, r in sorted(pilot.items(), key=lambda kv: _candidate_number(kv[0])):
        n, acc = int(r.get("n_valid", 0)), int(r.get("c0_accepted", 0))
        eligible = bool(r.get("reference_ok")) and n > 0 and acc <= MAX_C0_ACCEPTED_FOR_ELIGIBILITY and not (n < 4 and acc == n)
        reason = ("reference fix not accepted by the ValidationEngine/held-out" if not r.get("reference_ok") else
                  "no valid pilot attempts" if n <= 0 else
                  f"C0 accepted {acc} of {n}: at ceiling" if (acc > MAX_C0_ACCEPTED_FOR_ELIGIBILITY or (n < 4 and acc == n)) else "eligible")
        rows.append({"bug": bug, "reference_ok": bool(r.get("reference_ok")), "c0_accepted": acc, "n_valid": n, "eligible": eligible, "reason": reason})
    ranked = sorted((x for x in rows if x["eligible"]), key=lambda x: (x["c0_accepted"], _candidate_number(x["bug"])))
    selected = [x["bug"] for x in ranked[:MAX_SELECTED]]
    run_study = len([x for x in rows if x["eligible"]]) >= MIN_ELIGIBLE
    return {"rule": "eligible iff reference fix accepted AND C0 pilot acceptance <= 3 of 4 (an incomplete pilot where every valid attempt was accepted is treated as at ceiling); "
                    "keep up to three by lowest C0 acceptance then candidate number; fewer than two eligible = study not run",
            "rows": rows, "selected": selected if run_study else [], "study_runs": run_study}


def write_selection_record(path: Path, record: dict) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(record, indent=1, sort_keys=True), encoding="utf-8")
