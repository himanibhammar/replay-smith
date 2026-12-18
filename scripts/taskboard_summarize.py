"""Aggregate storage/research/taskboard/run/pipeline/*.json into pipeline_summary.json and pipeline_report.md (per bug, per stage).
Everything is computed from the stored per-workload records; nothing is estimated."""
import collections
import json
import statistics as st
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "storage/research/taskboard/run_v2"          # the corrected run; storage/research/taskboard/run is superseded (see its INVALID_SYNTHESIS_STAGE.md)
OUT = ROOT / "storage/research/taskboard"


def ok(x): return isinstance(x, dict) and x.get("status") == "OK"


def main():
    recs = [json.loads(p.read_text()) for p in sorted((RUN / "pipeline").glob("TB-*_TB-*.json"))]
    locs = {p.name.split("_")[0]: json.loads(p.read_text()) for p in (RUN / "pipeline").glob("*_localization.json")}
    per, md = {}, ["# TaskBoard generalization run (existing pipeline, no tuning)", "",
                   "Per bug: 10 seeded workflows recorded on the buggy app. Stages: replay, ReplayDD, Necessity Map, regression synthesis (per workflow); localization (once per bug, workload independent scenarios); C0/C1/C2 spec building and leak scan. No repair step.", ""]
    for bug in ("TB-001", "TB-002", "TB-003"):
        rs = [r for r in recs if r["bug"] == bug]
        if not rs:
            continue
        rep = [r for r in rs if r["stages"].get("reproduction", {}).get("assessment") == "REPRODUCED"]
        rdd = [r for r in rep if ok(r["stages"].get("replaydd"))]
        nec = [r for r in rep if ok(r["stages"].get("necessity"))]
        syn = [r for r in rep if ok(r["stages"].get("synthesis"))]
        syn_out = collections.Counter(r["stages"]["synthesis"].get("verification") for r in syn)
        disc = sum(1 for r in syn if r["stages"]["synthesis"].get("discriminating"))
        red = [(r["stages"]["replaydd"]["original"], r["stages"]["replaydd"]["minimized"]) for r in rdd]
        exact = sum(1 for r in rdd if r["replaydd_vs_truth"]["exact"])
        min1 = sum(1 for r in rdd if r["stages"]["replaydd"].get("is_1_minimal") is True)
        trig = sum(1 for r in nec if r["necessity_vs_truth"]["trigger_identified"])
        anytrig = sum(1 for r in nec if r["necessity_vs_truth"]["triggers_labelled"] > 0)
        noise_rec = [r["necessity_vs_truth"]["noise_recall"] for r in nec if r["necessity_vs_truth"]["noise_recall"] is not None]
        setup_rec = [r["necessity_vs_truth"]["setup_recall"] for r in nec if r["necessity_vs_truth"]["setup_recall"] is not None]
        specs = [r["specs"] for r in rep if isinstance(r.get("specs"), dict) and "error" not in r["specs"]]
        spec_err = [r["specs"] for r in rep if isinstance(r.get("specs"), dict) and "error" in r["specs"]]
        built = {c: sum(1 for s in specs if c in s and "error" not in s[c]) for c in ("C0", "C1", "C2")}
        leaks = sum(1 for s in specs for c in ("C0", "C1", "C2") if c in s and (s[c].get("leaks_taskboard") or s[c].get("leaks_builder")))
        ecd = {c: sum(1 for s in specs if c in s and s[c].get("evidence_contains_defect")) for c in ("C1", "C2")}
        nfd = {c: sum(1 for s in specs if c in s and s[c].get("named_file_contains_defect")) for c in ("C1", "C2")}
        ftest = sum(1 for s in specs if "C1" in s and s[c := "C1"].get("has_failing_test_section"))
        loc = locs.get(bug, {})
        ta = loc.get("tie_aware", {}) or {}
        per[bug] = {"stages": {"replay": {"ok": len(rep), "total": len(rs)}, "replaydd": {"ok": len(rdd), "total": len(rep)}, "synthesis": {"ok": len(syn), "total": len(rep)}},
                    "replaydd_reduction": f"{st.mean(a for a, _ in red):.1f}->{st.mean(b for _, b in red):.1f}" if red else "",
                    "replaydd_exact_essential": exact, "replaydd_1_minimal": min1,
                    "necessity_triggers_found": trig, "necessity_any_trigger_label": anytrig, "necessity_noise_recall_mean": round(st.mean(noise_rec), 3) if noise_rec else None,
                    "necessity_setup_recall_mean": round(st.mean(setup_rec), 3) if setup_rec else None, "synthesis_verification": dict(syn_out), "synthesis_discriminating": disc,
                    "localization": {"status": loc.get("status"), "top1": loc.get("top1"), "top_tie_group": loc.get("top_tie_group"), "discrimination": loc.get("discrimination"),
                                     "rank_interval": ta.get("rank_interval"), "defect_in_top_tie_group": ta.get("in_top_tie_group"), "defect_lines": ta.get("defect_lines")},
                    "localization_rank_interval": ta.get("rank_interval") or None,
                    "specs_built": built, "spec_errors": [s["error"] for s in spec_err][:3], "leak_findings": leaks, "evidence_contains_defect": ecd, "named_file_contains_defect": nfd, "c1_has_failing_test_section": ftest,
                    "truth_defect": rs[0].get("truth_defect")}
        P = per[bug]
        md += [f"## {bug}", "", f"- ground-truth defect: `{P['truth_defect']['file']}` function `{P['truth_defect']['function']}()` line(s) {P['truth_defect']['lines']}",
               f"- replay reproduced: **{len(rep)}/{len(rs)}** workflows",
               f"- ReplayDD ok: {len(rdd)}/{len(rep)}; mean steps {P['replaydd_reduction']}; kept set equals the essential set exactly in **{exact}/{len(rdd)}**; 1-minimal verified {min1}/{len(rdd)}",
               f"- Necessity Map ok: {len(nec)}/{len(rep)}; ground-truth trigger labelled TRIGGER in **{trig}/{len(nec)}** (any TRIGGER label: {anytrig}); noise recall {P['necessity_noise_recall_mean']}; setup recall {P['necessity_setup_recall_mean']}",
               f"- regression synthesis ok: {len(syn)}/{len(rep)}; verification outcomes {dict(syn_out)}; discriminating visible tests: **{disc}/{len(syn)}**",
               f"- localization: status {loc.get('status')}, top1 `{loc.get('top1')}`, top tie group {loc.get('top_tie_group')}, defect rank interval {ta.get('rank_interval')}, defect in top tie group: {ta.get('in_top_tie_group')}, discrimination {loc.get('discrimination')}",
               f"- specs built (C0/C1/C2): {built}; leak findings: {leaks}; C1 has failing-test section in {ftest}/{len(specs)}",
               f"- `evidence_contains_defect` (named function contains the defect): C1 **{ecd['C1']}/{len(specs)}**, C2 {ecd['C2']}/{len(specs)} (file only: C1 {nfd['C1']}, C2 {nfd['C2']})", ""]
        if spec_err:
            md.append(f"- spec-building errors: {[s['error'] for s in spec_err][:3]}")
            md.append("")
    (OUT / "pipeline_summary.json").write_text(json.dumps({"per_bug": per, "n_records": len(recs)}, indent=1))
    (OUT / "pipeline_report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
