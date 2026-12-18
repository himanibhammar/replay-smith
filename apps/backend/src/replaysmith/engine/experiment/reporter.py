"""Results reporter: results/<experiment>/report.md + report.json. Descriptive only (no p-values); explicit denominators.

Refuses to put `plumbing_only=true` (mock/rehearsal) records into a research report: mixed directories are an error, and an
all-mock directory is only reported with --rehearsal, under a loud REHEARSAL banner.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Optional

from replaysmith.engine.experiment.runner import SHADOW_NOTE

NON_REASONING = ("INFRA_FAILURE", "INCOMPLETE", "BUDGET_STOP")        # excluded from the reasoning-success denominator, listed separately
CATEGORIES = ["ACCEPTED", "OVERFIT", "WRONG_LOGIC", "WRONG_LOCATION", "SCOPE_VIOLATION", "MALFORMED_EDIT", "NO_EDIT", "BUDGET_STOP", "INFRA_FAILURE", "INCOMPLETE"]

CAVEAT = ("**Caveats (fixed text).** Three seeded bugs in one application (DemoShop), small n per cell, a single model, held-out tests written by "
          "the same team that built the tool, hosted-model nondeterminism (results can differ on rerun), and no basis for generalisation to other "
          "applications or bug types. Intervals are Wilson 95% and descriptive; no significance tests are reported because n is far too small. "
          "WRONG_LOCATION and `evidence_contains_defect` are diagnostics, never successes.")


class MixedRecords(RuntimeError):
    pass


def wilson(k: int, n: int, z: float = 1.959964) -> Optional[tuple[float, float]]:
    if n <= 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(max(0.0, c - h), 4), round(min(1.0, c + h), 4))


def load_records(results_dir: Path) -> tuple[list[dict], list[dict]]:
    runs = Path(results_dir) / "runs"
    originals, reruns = [], []
    for p in sorted(runs.glob("*.json")):
        rec = json.loads(p.read_text(encoding="utf-8"))
        (reruns if rec.get("rerun_of") else originals).append(rec)
    return originals, reruns


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.fmean(xs), 4) if xs else None


def cell_stats(recs: list[dict]) -> dict:
    valid = [r for r in recs if r.get("failure_category") not in NON_REASONING]
    acc = sum(1 for r in valid if r.get("accepted"))
    cats = Counter(r.get("failure_category") for r in recs)
    shadow = [r.get("shadow_inr") for r in recs if r.get("shadow_inr") is not None]
    return {"n_attempted": len(recs), "n_completed": len(valid), "n_accepted": acc,
            "n_overfit": cats["OVERFIT"], "n_scope_violations": cats["SCOPE_VIOLATION"],
            "acceptance_rate": round(acc / len(valid), 4) if valid else None, "acceptance_wilson95": wilson(acc, len(valid)),
            "mean_iterations": _mean([r.get("iterations_used") for r in valid]),
            "mean_tokens": _mean([(r.get("input_tokens") or 0) + (r.get("output_tokens") or 0) + (r.get("thinking_tokens") or 0) for r in recs]),
            "total_tokens": sum((r.get("input_tokens") or 0) + (r.get("output_tokens") or 0) + (r.get("thinking_tokens") or 0) for r in recs),
            "mean_inr": _mean([r.get("inr") for r in recs]), "total_inr": round(sum(r.get("inr") or 0 for r in recs), 4),
            "mean_shadow_inr": _mean(shadow), "total_shadow_inr": round(sum(shadow), 4) if shadow else None,
            "mean_wall_seconds": _mean([r.get("wall_seconds") for r in recs]), "failure_categories": {c: cats[c] for c in CATEGORIES if cats[c]}}


def build_report(results_dir: Path, rehearsal: bool = False) -> dict:
    results_dir = Path(results_dir)
    recs, reruns = load_records(results_dir)
    studies = {r.get("study", "primary") for r in recs + reruns}
    if len(studies) > 1:
        raise MixedRecords(f"results directory mixes studies {sorted(studies)}; the primary and the exploratory iterative study are never pooled")
    study = next(iter(studies)) if studies else "primary"
    plumb = {bool(r.get("plumbing_only")) for r in recs + reruns}
    if len(plumb) > 1:
        raise MixedRecords("results directory mixes plumbing_only (mock) and real records; refusing to build research tables")
    if plumb == {True} and not rehearsal:
        raise MixedRecords("all records are plumbing_only=true (mock/rehearsal); pass rehearsal=True (--rehearsal) to report them as a REHEARSAL")
    if plumb == {False} and rehearsal:
        raise MixedRecords("--rehearsal given but the records are real research records")
    plan = json.loads((results_dir / "plan.json").read_text(encoding="utf-8")) if (results_dir / "plan.json").exists() else {}
    state = json.loads((results_dir / "runner_state.json").read_text(encoding="utf-8")) if (results_dir / "runner_state.json").exists() else {}
    freeze = {}
    for cand in ("docs/research/ablation_freeze_2026-12-18_v3.json",):
        pth = Path(__file__).resolve().parents[6] / cand
        if pth.exists():
            freeze = json.loads(pth.read_text(encoding="utf-8"))
    modes = sorted({r.get("billing_mode", "paid") for r in recs})
    cells, strata = {}, {}
    for b in sorted({r["bug"] for r in recs}):
        for a in ("C0", "C1", "C2"):
            sel = [r for r in recs if r["bug"] == b and r["arm"] == a]
            if sel:
                cells[f"{b}/{a}"] = cell_stats(sel)
    for a in ("C0", "C1", "C2"):
        for flag in (True, False):
            sel = [r for r in recs if r["arm"] == a and bool(r.get("evidence_contains_defect")) is flag]
            if sel:
                strata[f"{a}/evidence_contains_defect={flag}"] = {"bugs": sorted({r["bug"] for r in sel}), **cell_stats(sel)}
    arms = {a: cell_stats([r for r in recs if r["arm"] == a]) for a in ("C0", "C1", "C2") if any(r["arm"] == a for r in recs)}
    rep = {
        "header": {"experiment": plan.get("experiment"), "study": study, "study_label": plan.get("study_label") or ("iterative, exploratory" if study == "secondary" else "primary (single-shot)"),
                   "max_iterations": plan.get("max_iterations"), "feedback_enabled": plan.get("feedback_enabled"), "rehearsal_plumbing_only": plumb == {True}, "billing_modes": modes,
                   "model_ids": sorted({r.get("model_id") for r in recs}), "aider_version": (freeze.get("aider") or {}).get("version"),
                   "freeze_version": plan.get("freeze_version") or (recs[0].get("freeze_version") if recs else None), "config_hash": plan.get("config_hash"),
                   "plan_sha256": plan.get("plan_sha256"), "policy_sha256": (freeze.get("policy") or {}).get("sha256"), "seed": plan.get("seed"), "k": plan.get("k"),
                   "planned_runs": plan.get("n_runs"), "stopped_reason": state.get("stopped_reason"), "spec_packages": freeze.get("spec_packages"),
                   "heldout_suites_sha256": freeze.get("heldout_suites_sha256")},
        "per_bug_arm": cells, "per_arm": arms, "stratified_by_evidence_contains_defect": strata,
        "separate_lists": {
            "infra_failures": [r["run_id"] for r in recs if r.get("failure_category") == "INFRA_FAILURE"],
            "budget_stops": [r["run_id"] for r in recs if r.get("failure_category") == "BUDGET_STOP"],
            "incomplete": [r["run_id"] for r in recs if r.get("failure_category") == "INCOMPLETE"],
            "needs_manual_review": [r["run_id"] for r in recs if r.get("needs_manual_review")],
            "reruns": [{"run_id": r["run_id"], "rerun_of": r["rerun_of"], "reason": r.get("rerun_reason"), "category": r.get("failure_category")} for r in reruns]},
        "caveat": CAVEAT, "shadow_note": SHADOW_NOTE if "free_tier_shadow" in modes else None,
    }
    return rep


def _fmt_ci(ci):
    return "n/a" if not ci else f"{ci[0]:.2f}-{ci[1]:.2f}"


def _table(title: str, rows: dict) -> list[str]:
    out = [f"### {title}", "", "| cell | attempted | completed (denominator) | accepted | acc. rate | Wilson 95% | overfit | scope viol. | mean iter | mean tokens | total INR | total shadow INR | mean s | categories |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for k, v in rows.items():
        rate = "n/a" if v["acceptance_rate"] is None else f"{v['acceptance_rate']:.2f}"
        cat = ", ".join(f"{c} {n}" for c, n in v["failure_categories"].items())
        out.append(f"| {k} | {v['n_attempted']} | {v['n_completed']} | {v['n_accepted']}/{v['n_completed']} | {rate} | {_fmt_ci(v['acceptance_wilson95'])} | {v['n_overfit']} | "
                   f"{v['n_scope_violations']} | {v['mean_iterations']} | {v['mean_tokens']} | {v['total_inr']} | {v['total_shadow_inr']} | {v['mean_wall_seconds']} | {cat} |")
    return out + [""]


def render_markdown(rep: dict) -> str:
    h = rep["header"]
    secondary = h["study"] == "secondary"
    L = [f"# ReplaySmith repair ablation: results ({h['study_label']})", ""]
    if secondary:
        L += ["> **ITERATIVE, EXPLORATORY study (secondary).** Up to 3 iterations with the redacted agent-visible feedback loop, arm C1 only, one attempt per bug. "
              "Descriptive only: these results are never pooled with, and must never be compared inferentially against, the primary single-shot study. "
              "No confidence intervals or strata are shown because n = 1 per bug.", ""]
    if h["rehearsal_plumbing_only"]:
        L += ["> **REHEARSAL (plumbing_only = true). These records came from a scripted MOCK model. They are NOT research results and say nothing about repair ability.**", ""]
    L += ["## Header", "", f"- study: **{h['study_label']}**  |  max iterations {h['max_iterations']}  |  feedback {'on' if h['feedback_enabled'] else 'off'}",
          f"- experiment: `{h['experiment']}`  |  K = {h['k']}  |  planned runs: {h['planned_runs']}  |  seed: {h['seed']}",
          f"- billing mode(s): **{', '.join(h['billing_modes'])}**  |  model id(s): {', '.join(map(str, h['model_ids']))}  |  Aider {h['aider_version']}",
          f"- frozen: version `{h['freeze_version']}`, config hash `{(h['config_hash'] or '')[:16]}`, policy `{(h['policy_sha256'] or '')[:16]}`, plan `{(h['plan_sha256'] or '')[:16]}`",
          f"- runner stopped because: {h['stopped_reason'] or 'ran to completion'}", ""]
    if rep["shadow_note"]:
        L += [f"> **{rep['shadow_note']}**", ""]
    L += ["## Results (descriptive; denominators are reasoning attempts only: INFRA_FAILURE, BUDGET_STOP and INCOMPLETE are excluded and listed below)", ""]
    if secondary:
        L += _table("Per bug and arm (exploratory, descriptive)", rep["per_bug_arm"])
    else:
        L += _table("Per arm (all bugs pooled by plain sum)", rep["per_arm"]) + _table("Per bug and arm", rep["per_bug_arm"])
        L += _table("Stratified by evidence_contains_defect (covariate recorded before any run)", rep["stratified_by_evidence_contains_defect"])
    s = rep["separate_lists"]
    L += ["## Infrastructure, budget and incomplete runs (not in the denominators)", "",
          f"- INFRA_FAILURE ({len(s['infra_failures'])}): {', '.join(s['infra_failures']) or 'none'}",
          f"- BUDGET_STOP ({len(s['budget_stops'])}): {', '.join(s['budget_stops']) or 'none'}",
          f"- INCOMPLETE ({len(s['incomplete'])}): {', '.join(s['incomplete']) or 'none'}",
          f"- flagged for manual review ({len(s['needs_manual_review'])}): {', '.join(s['needs_manual_review']) or 'none'}",
          f"- manual reruns (original records are kept; reruns are not pooled into the tables above): "
          f"{'; '.join(r['run_id'] + ' of ' + r['rerun_of'] + ' (' + str(r['reason']) + ') -> ' + str(r['category']) for r in s['reruns']) or 'none'}", "", rep["caveat"], ""]
    return "\n".join(L)


def write_combined(primary_dir: Path, secondary_dir: Path, out_path: Path, rehearsal: bool = False) -> None:
    """One document, two SEPARATE sections. There is deliberately no column or sentence comparing the two studies."""
    p, s = build_report(primary_dir, rehearsal), build_report(secondary_dir, rehearsal)
    if p["header"]["study"] != "primary" or s["header"]["study"] != "secondary":
        raise MixedRecords("write_combined needs (primary_dir, secondary_dir) with matching study labels")
    out_path.write_text(render_markdown(p) + "\n\n---\n\n" + render_markdown(s), encoding="utf-8")


def write_report(results_dir: Path, rehearsal: bool = False) -> dict:
    rep = build_report(results_dir, rehearsal)
    Path(results_dir, "report.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    Path(results_dir, "report.md").write_text(render_markdown(rep), encoding="utf-8")
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("results_dir")
    ap.add_argument("--rehearsal", action="store_true")
    a = ap.parse_args(argv)
    try:
        write_report(Path(a.results_dir), a.rehearsal)
    except MixedRecords as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    print(f"wrote {a.results_dir}/report.md and report.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
