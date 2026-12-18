import json
import math

import pytest

from replaysmith.engine.experiment import reporter
from replaysmith.engine.experiment.reporter import MixedRecords, build_report, render_markdown, wilson, write_report


def rec(bug, arm, i, cat, plumbing=False, **kw):
    base = {"run_id": f"{bug}-{arm}-a{i}", "bug": bug, "arm": arm, "attempt": i, "failure_category": cat, "accepted": cat == "ACCEPTED", "plumbing_only": plumbing,
            "billing_mode": "paid", "model_id": "m", "iterations_used": 2, "input_tokens": 1000, "output_tokens": 100, "thinking_tokens": 0, "inr": 1.5,
            "shadow_inr": None, "wall_seconds": 30.0, "evidence_contains_defect": arm != "C0"}
    base.update(kw)
    return base


def write(tmp, records, plan=True):
    (tmp / "runs").mkdir(parents=True, exist_ok=True)
    for r in records:
        (tmp / "runs" / f"{r['run_id']}.json").write_text(json.dumps(r))
    if plan:
        (tmp / "plan.json").write_text(json.dumps({"experiment": "t", "k": 2, "n_runs": len(records), "seed": 270512, "plan_sha256": "ab" * 32, "config_hash": "cd" * 32, "freeze_version": "2026-12-18-v3"}))


def test_wilson_known_values():
    lo, hi = wilson(3, 6)
    assert (lo, hi) == (pytest.approx(0.1876, abs=1e-3), pytest.approx(0.8124, abs=1e-3))
    assert wilson(0, 0) is None and wilson(0, 5)[0] == 0.0 and wilson(5, 5)[1] == 1.0


def test_cell_counts_denominators_and_separate_lists(tmp_path):
    rs = [rec("BUG-001", "C1", 1, "ACCEPTED"), rec("BUG-001", "C1", 2, "OVERFIT"), rec("BUG-001", "C1", 3, "INFRA_FAILURE", needs_manual_review=True),
          rec("BUG-001", "C1", 4, "INCOMPLETE", needs_manual_review=True), rec("BUG-001", "C1", 5, "BUDGET_STOP"), rec("BUG-001", "C1", 6, "SCOPE_VIOLATION")]
    write(tmp_path, rs)
    rep = build_report(tmp_path)
    c = rep["per_bug_arm"]["BUG-001/C1"]
    assert (c["n_attempted"], c["n_completed"], c["n_accepted"], c["n_overfit"], c["n_scope_violations"]) == (6, 3, 1, 1, 1)
    assert c["acceptance_rate"] == pytest.approx(1 / 3, abs=1e-4) and c["acceptance_wilson95"] == wilson(1, 3)
    assert c["total_inr"] == 9.0 and c["mean_iterations"] == 2.0 and c["total_tokens"] == 6600
    s = rep["separate_lists"]
    assert s["infra_failures"] == ["BUG-001-C1-a3"] and s["incomplete"] == ["BUG-001-C1-a4"] and s["budget_stops"] == ["BUG-001-C1-a5"] and len(s["needs_manual_review"]) == 2


def test_stratification_by_evidence_covariate(tmp_path):
    write(tmp_path, [rec("BUG-001", "C1", 1, "ACCEPTED"), rec("BUG-002", "C1", 1, "WRONG_LOGIC"), rec("BUG-003", "C1", 1, "WRONG_LOCATION", evidence_contains_defect=False),
                     rec("BUG-001", "C0", 1, "NO_EDIT")])
    st = build_report(tmp_path)["stratified_by_evidence_contains_defect"]
    assert st["C1/evidence_contains_defect=True"]["n_attempted"] == 2 and st["C1/evidence_contains_defect=True"]["n_accepted"] == 1
    assert st["C1/evidence_contains_defect=False"]["bugs"] == ["BUG-003"] and st["C0/evidence_contains_defect=False"]["n_attempted"] == 1


def test_refuses_to_mix_mock_into_research_tables(tmp_path):
    write(tmp_path, [rec("BUG-001", "C0", 1, "ACCEPTED", plumbing=True), rec("BUG-001", "C0", 2, "ACCEPTED", plumbing=False)])
    with pytest.raises(MixedRecords):
        build_report(tmp_path)
    with pytest.raises(MixedRecords):
        build_report(tmp_path, rehearsal=True)
    d2 = tmp_path / "mock"; write(d2, [rec("BUG-001", "C0", 1, "ACCEPTED", plumbing=True)])
    with pytest.raises(MixedRecords):
        build_report(d2)                                           # all-mock needs the explicit rehearsal flag
    md = render_markdown(build_report(d2, rehearsal=True))
    assert "REHEARSAL" in md and "NOT research results" in md
    d3 = tmp_path / "real"; write(d3, [rec("BUG-001", "C0", 1, "ACCEPTED")])
    with pytest.raises(MixedRecords):
        build_report(d3, rehearsal=True)


def test_markdown_header_caveat_shadow_note_and_no_p_values(tmp_path):
    write(tmp_path, [rec("BUG-001", "C0", 1, "ACCEPTED", billing_mode="free_tier_shadow", inr=0.0, shadow_inr=2.0)])
    md = render_markdown(write_report(tmp_path))
    md = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "free_tier_shadow" in md and "data-use terms" in md and "Three seeded bugs in one application" in md and "single model" in md
    assert "p-value" not in md.lower() and "p <" not in md.lower() and "Wilson" in md and "(not in the denominators)" in md
    assert json.loads((tmp_path / "report.json").read_text())["header"]["billing_modes"] == ["free_tier_shadow"]


def test_reruns_are_listed_separately_and_do_not_enter_the_tables(tmp_path):
    write(tmp_path, [rec("BUG-001", "C0", 1, "INFRA_FAILURE"), rec("BUG-001", "C0", 1, "ACCEPTED", run_id="BUG-001-C0-a1.rerun1", rerun_of="BUG-001-C0-a1", rerun_reason="docker restart")])
    rep = build_report(tmp_path)
    assert rep["per_bug_arm"]["BUG-001/C0"]["n_attempted"] == 1 and rep["separate_lists"]["reruns"][0]["reason"] == "docker restart"


# ------------------------------------------------------------------------------------------------ v4: study separation
def _study_plan(tmp, study):
    (tmp / "plan.json").write_text(json.dumps({"experiment": "t", "k": 1 if study == "secondary" else 5, "n_runs": 3, "seed": 270512, "plan_sha256": "ab" * 32, "config_hash": "cd" * 32,
                                               "freeze_version": "2026-12-18-v4", "study": study, "study_label": "iterative, exploratory" if study == "secondary" else "primary (single-shot)",
                                               "max_iterations": 3 if study == "secondary" else 1, "feedback_enabled": study == "secondary"}))


def test_a_directory_mixing_studies_is_refused(tmp_path):
    write(tmp_path, [rec("BUG-001", "C1", 1, "ACCEPTED", study="primary"), rec("BUG-001", "C1", 2, "ACCEPTED", study="secondary")])
    with pytest.raises(MixedRecords, match="never pooled"):
        build_report(tmp_path)


def test_secondary_report_is_labelled_exploratory_and_has_no_intervals_or_strata(tmp_path):
    write(tmp_path, [rec("BUG-001", "C1", 1, "ACCEPTED", study="secondary"), rec("BUG-002", "C1", 1, "WRONG_LOGIC", study="secondary"), rec("BUG-003", "C1", 1, "OVERFIT", study="secondary")], plan=False)
    _study_plan(tmp_path, "secondary")
    rep = build_report(tmp_path)
    md = render_markdown(rep)
    assert rep["header"]["study"] == "secondary" and rep["header"]["study_label"] == "iterative, exploratory" and rep["header"]["max_iterations"] == 3
    assert "ITERATIVE, EXPLORATORY" in md and "never pooled with" in md and "must never be compared inferentially" in md
    assert "Stratified by evidence_contains_defect" not in md and "Per arm (all bugs pooled" not in md and "(exploratory, descriptive)" in md


def test_primary_report_is_labelled_single_shot_and_keeps_its_strata(tmp_path):
    write(tmp_path, [rec("BUG-001", "C1", 1, "ACCEPTED", study="primary")], plan=False)
    _study_plan(tmp_path, "primary")
    md = render_markdown(build_report(tmp_path))
    assert "primary (single-shot)" in md and "Stratified by evidence_contains_defect" in md and "EXPLORATORY" not in md


def test_combined_document_keeps_two_separate_sections_with_no_comparison(tmp_path):
    from replaysmith.engine.experiment.reporter import write_combined
    a, b = tmp_path / "p", tmp_path / "s"
    write(a, [rec("BUG-001", "C1", 1, "ACCEPTED", study="primary")], plan=False); _study_plan(a, "primary")
    write(b, [rec("BUG-001", "C1", 1, "OVERFIT", study="secondary")], plan=False); _study_plan(b, "secondary")
    out = tmp_path / "combined.md"
    write_combined(a, b, out)
    md = out.read_text(encoding="utf-8")
    assert md.count("# ReplaySmith repair ablation: results") == 2 and "primary (single-shot)" in md and "iterative, exploratory" in md
    assert not any(w in md.lower() for w in ("difference between the studies", "improvement over", "vs. primary", "compared with the primary"))
    with pytest.raises(MixedRecords):
        write_combined(b, a, out)
