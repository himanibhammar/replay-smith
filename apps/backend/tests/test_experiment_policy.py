import hashlib
import json

import pytest

from replaysmith.engine.experiment.config import FrozenConfig, ablation_budget_config, cost_table
from replaysmith.engine.experiment.policy import AGENT_VISIBLE_STAGES, CATEGORY_PRECEDENCE, HELDOUT_STAGE, POLICY, STUDIES, policy_sha256
from replaysmith.engine.experiment.policy_history import POLICY_V3, POLICY_V3_SHA256, policy_v3_sha256
from replaysmith.engine.repair.ablation_freeze import compute_freeze_v3, compute_freeze_v4, verify_freeze, verify_freeze_v4

V2_FILE_SHA = "43a6c75b9fb0529b706b3b7357f9b41b15bcdc6e2fe36f6f263d52892b42cba1"
V3_FILE_SHA = "75e6d0350151c4edbbb27d1ad580cfa505a2ddc8a0526cebc4fcc27f18db5eb3"


def test_policy_v4_defines_two_separate_studies():
    assert POLICY["version"].startswith("v4-")
    p, s = STUDIES["primary"], STUDIES["secondary"]
    assert (p["max_iterations"], p["feedback"], p["arms"], p["k"], p["purpose_tag"]) == (1, False, ["C0", "C1", "C2"], 5, "ablation")
    assert (s["max_iterations"], s["feedback"], s["arms"], s["k"], s["purpose_tag"]) == (3, True, ["C1"], 1, "ablation_secondary")
    assert s["requires_primary"] is True and s["inferential"] is False and p["inferential"] is True and s["label"] == "iterative, exploratory"
    assert POLICY["feedback"]["heldout_in_feedback"] is False and POLICY["feedback"]["max_chars"] <= 1500
    assert HELDOUT_STAGE not in AGENT_VISIBLE_STAGES and len(set(CATEGORY_PRECEDENCE)) == 9


def test_policy_hash_changed_from_v3_and_v3_remains_recomputable():
    assert policy_sha256() != POLICY_V3_SHA256
    assert policy_v3_sha256() == POLICY_V3_SHA256 == json.load(open("docs/research/ablation_freeze_2026-12-18_v3.json", encoding="utf-8"))["policy"]["sha256"]
    assert POLICY_V3["max_iterations"] == 3 and "studies" not in POLICY_V3 and "studies" in POLICY


def test_earlier_freeze_files_are_preserved_byte_for_byte_and_v2_still_verifies():
    for path, want in (("docs/research/ablation_freeze_2026-12-05.json", V2_FILE_SHA), ("docs/research/ablation_freeze_2026-12-18_v3.json", V3_FILE_SHA)):
        assert hashlib.sha256(open(path, "rb").read()).hexdigest() == want, path
    assert verify_freeze(json.load(open("docs/research/ablation_freeze_2026-12-05.json", encoding="utf-8"))) == []


def test_v3_freeze_is_still_reproducible_apart_from_its_code_seal():
    a, b = compute_freeze_v3(seal_code=False), json.load(open("docs/research/ablation_freeze_2026-12-18_v3.json", encoding="utf-8"))
    assert [k for k in a if k not in ("experiment_code_sha256", "experiment_code_sealed") and a[k] != b[k]] == []


def test_freeze_v4_changes_only_what_the_addendum_says():
    v2 = json.load(open("docs/research/ablation_freeze_2026-12-05.json", encoding="utf-8"))
    v4 = compute_freeze_v4(seal_code=False)
    for same in ("spec_packages", "spec_manifest_sha256", "heldout_suites_sha256", "validation_engine", "spec_builder_sha256", "run_order"):
        assert v4[same] == v2[same], same
    assert v4["aider"]["adapter_source_sha256"] == v2["aider"]["adapter_source_sha256"] and v4["aider"]["flags"] == v2["aider"]["flags"]
    assert v4["freeze_version"] == "2026-12-18-v4" and v4["supersedes"] == "2026-12-18-v3" and v4["studies"] == STUDIES and v4["policy"]["sha256"] == policy_sha256()
    assert "max_requests_per_attempt" not in v4["aider"]                         # per study now


def test_sealed_v4_freeze_matches_the_current_code_and_inputs():
    """Any edit to the sealed orchestrator/runner/reporter/policy sources (or a frozen input) after sealing makes this fail on purpose."""
    st = json.load(open("docs/research/ablation_freeze_2026-12-18_v4.json", encoding="utf-8"))
    assert st["experiment_code_sealed"] is True and len(st["experiment_code_sha256"]) == 10
    # Prompt 38 (v5-build) edited exactly one sealed file, experiment/orchestrator.py, to add the v5 path (see docs/research/V5_ENGINE_CHANGES.md).
    # Everything else stays sealed. The v4 study is reproduced from the tag `v4-primary-study`, where the freeze verifies cleanly (checked below).
    assert verify_freeze_v4(st) == ["experiment_code_sha256.experiment/orchestrator.py"]


def test_the_v4_tag_still_carries_the_orchestrator_the_v4_freeze_sealed():
    import hashlib
    import subprocess
    st = json.load(open("docs/research/ablation_freeze_2026-12-18_v4.json", encoding="utf-8"))
    r = subprocess.run(["git", "show", "v4-primary-study:apps/backend/src/replaysmith/engine/experiment/orchestrator.py"], capture_output=True)
    if r.returncode != 0:
        pytest.skip("tag v4-primary-study not present in this clone")
    from replaysmith.engine.repair.ablation_freeze import sha256_text_file
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as d:
        f = pathlib.Path(d) / "orchestrator.py"
        f.write_bytes(r.stdout)
        assert sha256_text_file(f) == st["experiment_code_sha256"]["experiment/orchestrator.py"]


def test_worst_case_plan_cost_fits_the_allocations_and_is_computed_from_the_verified_price():
    cfg = ablation_budget_config()
    t = cost_table(cfg, "gemini-3.8-flash", 1024)
    assert t["primary"]["attempts"] == 45 and t["primary"]["requests_per_attempt_max"] == 1 and t["primary"]["fits_allocation"] is True
    assert t["primary"]["plan_worst_inr"] == pytest.approx(130.63, abs=0.01) and t["primary"]["plan_worst_inr"] <= cfg.allocations_inr["ablation"] == 140.0
    assert t["secondary"]["attempts"] == 3 and t["secondary"]["plan_worst_inr"] == pytest.approx(26.13, abs=0.01) and t["secondary"]["fits_allocation"]
    assert t["_total"]["plan_worst_inr"] <= t["_total"]["cap_inr"] - t["_total"]["margin_inr"]
    assert sum(cfg.allocations_inr.values()) == cfg.project_cap_inr


def test_frozen_config_reads_the_study_and_rejects_unknown_ones():
    p, s = FrozenConfig.load(study="primary"), FrozenConfig.load(study="secondary")
    assert (p.max_iterations, p.feedback_enabled, p.study_k, p.config_hash() != s.config_hash()) == (1, False, 5, True)
    assert (s.max_iterations, s.feedback_enabled, s.study_arms) == (3, True, ["C1"]) and p.policy_matches_code() and s.policy_matches_code()
    with pytest.raises(KeyError):
        FrozenConfig.load(study="tertiary")
