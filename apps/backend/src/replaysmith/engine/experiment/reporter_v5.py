"""v5 reporter: arms C0 / C0R / C1, pilot reported separately and never pooled, Wilson 95% intervals with explicit denominators,
risk differences C1-C0, C1-C0R, C0R-C0 with Newcombe (hybrid score) intervals, strata by ``evidence_contains_defect``. No p-values.

Pure functions over record dicts (``plumbing_only`` records are refused). Reuses the v4 ``wilson`` and cell statistics unchanged.
"""
from __future__ import annotations

import math
from typing import Optional

from replaysmith.engine.experiment.reporter import MixedRecords, cell_stats, wilson

ARMS_V5 = ("C0", "C0R", "C1")
CONTRASTS = (("C1", "C0"), ("C1", "C0R"), ("C0R", "C0"))
NON_REASONING = ("INFRA_FAILURE", "INCOMPLETE", "BUDGET_STOP")
CAVEAT_V5 = ("**Caveats (fixed text).** Bugs authored by the same party that built the tool and the held-out suites (likely shared blind spots with a model of the same "
             "family); a derived reference app of one family; bugs selected because a ticket-only agent struggled on them (pilot selection bias); small K; a single model; "
             "hosted-model nondeterminism; costs are locally computed and thinking tokens are unverified. Intervals are descriptive; no significance tests are reported. "
             "Pilot attempts are excluded from the main analysis and never pooled with it. v4 results are never pooled with v5. `evidence_contains_defect` is a diagnostic, never a success.")


def _split(recs: list) -> tuple:
    if any(r.get("plumbing_only") for r in recs):
        raise MixedRecords("plumbing_only (mock) records must never enter research tables")
    studies = {r.get("study") for r in recs}
    return [r for r in recs if r.get("study") == "v5_pilot"], [r for r in recs if r.get("study") == "v5_main"], studies


def wilson_exact(k: int, n: int, z: float = 1.959964) -> Optional[tuple]:
    if n <= 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def newcombe_diff(k1: int, n1: int, k2: int, n2: int) -> Optional[dict]:
    """Risk difference p1 - p2 with Newcombe's hybrid-score interval (method 10) built from the two Wilson intervals."""
    if n1 <= 0 or n2 <= 0:
        return None
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = wilson_exact(k1, n1)
    l2, u2 = wilson_exact(k2, n2)
    d = p1 - p2
    lo = d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2)
    hi = d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)
    return {"difference": round(d, 4), "ci95": (round(lo, 4), round(hi, 4)), "n": (n1, n2), "k": (k1, k2)}


def _valid(rs: list) -> list:
    return [r for r in rs if r.get("failure_category") not in NON_REASONING]


def contrasts(recs: list) -> dict:
    out = {}
    for a, b in CONTRASTS:
        ra, rb = _valid([r for r in recs if r["arm"] == a]), _valid([r for r in recs if r["arm"] == b])
        out[f"{a}-{b}"] = newcombe_diff(sum(1 for r in ra if r.get("accepted")), len(ra), sum(1 for r in rb if r.get("accepted")), len(rb))
    return out


def same_direction_in_every_bug(recs: list, a: str, b: str) -> Optional[bool]:
    signs = []
    for bug in sorted({r["bug"] for r in recs}):
        ra, rb = _valid([r for r in recs if r["bug"] == bug and r["arm"] == a]), _valid([r for r in recs if r["bug"] == bug and r["arm"] == b])
        if not ra or not rb:
            return None
        d = sum(1 for r in ra if r.get("accepted")) / len(ra) - sum(1 for r in rb if r.get("accepted")) / len(rb)
        signs.append((d > 0) - (d < 0))
    return bool(signs) and all(s == signs[0] and s != 0 for s in signs)


def suggestive(recs: list, a: str, b: str) -> dict:
    """Pre-registered rule: pooled Wilson intervals do not overlap AND the direction is the same in every selected bug."""
    ra, rb = _valid([r for r in recs if r["arm"] == a]), _valid([r for r in recs if r["arm"] == b])
    ia, ib = wilson_exact(sum(1 for r in ra if r.get("accepted")), len(ra)), wilson_exact(sum(1 for r in rb if r.get("accepted")), len(rb))
    if not ia or not ib:
        return {"suggestive": None, "reason": "no valid attempts in one arm"}
    pa, pb = sum(1 for r in ra if r.get("accepted")) / len(ra), sum(1 for r in rb if r.get("accepted")) / len(rb)
    separated = ia[0] > ib[1] if pa > pb else (ib[0] > ia[1] if pb > pa else False)
    consistent = same_direction_in_every_bug(recs, a, b)
    return {"suggestive": bool(separated and consistent), "intervals_separated": bool(separated), "same_direction_in_every_bug": consistent}


def build_report_v5(records: list) -> dict:
    pilot, main, studies = _split(records)
    if studies - {"v5_pilot", "v5_main"}:
        raise MixedRecords(f"unknown or mixed studies in v5 records: {sorted(map(str, studies))}")
    rep = {"caveat": CAVEAT_V5, "label_pilot": "calibration pilot (C0 only); excluded from the main analysis, never pooled",
           "pilot": {b: cell_stats([r for r in pilot if r["bug"] == b]) for b in sorted({r["bug"] for r in pilot})}}
    rep["main"] = {"per_bug_arm": {f"{b}/{a}": cell_stats([r for r in main if r["bug"] == b and r["arm"] == a])
                                   for b in sorted({r["bug"] for r in main}) for a in ARMS_V5 if any(r["bug"] == b and r["arm"] == a for r in main)},
                   "per_arm": {a: cell_stats([r for r in main if r["arm"] == a]) for a in ARMS_V5 if any(r["arm"] == a for r in main)},
                   "risk_differences_pooled": contrasts(main) if main else {},
                   "risk_differences_per_bug": {b: contrasts([r for r in main if r["bug"] == b]) for b in sorted({r["bug"] for r in main})},
                   "stratified_by_evidence_contains_defect": {f"{a}/evidence_contains_defect={flag}": {"bugs": sorted({r["bug"] for r in sel}), **cell_stats(sel)}
                                                              for a in ARMS_V5 for flag in (True, False)
                                                              for sel in [[r for r in main if r["arm"] == a and bool(r.get("evidence_contains_defect")) is flag]] if sel},
                   "suggestive": {f"{a}-{b}": suggestive(main, a, b) for a, b in CONTRASTS} if main else {},
                   "c0_near_ceiling": (lambda rs: (sum(1 for r in rs if r.get("accepted")) / len(rs) >= 0.9) if rs else None)(_valid([r for r in main if r["arm"] == "C0"]))}
    rep["separate_lists"] = {k: [r["run_id"] for r in records if r.get("failure_category") == v] for k, v in
                             (("infra_failures", "INFRA_FAILURE"), ("budget_stops", "BUDGET_STOP"), ("incomplete", "INCOMPLETE"))}
    return rep
