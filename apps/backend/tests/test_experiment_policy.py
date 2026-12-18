import json

from replaysmith.engine.experiment.policy import AGENT_VISIBLE_STAGES, CATEGORY_PRECEDENCE, HELDOUT_STAGE, POLICY, policy_sha256
from replaysmith.engine.repair.ablation_freeze import compute_freeze_v3


def test_policy_is_deterministic_and_matches_protocol_numbers():
    assert policy_sha256() == policy_sha256()
    assert POLICY["max_iterations"] == 3 and POLICY["max_requests_per_iteration"] == 1
    assert POLICY["feedback"]["heldout_in_feedback"] is False and POLICY["feedback"]["max_chars"] <= 1500
    assert HELDOUT_STAGE not in AGENT_VISIBLE_STAGES and "heldout" not in " ".join(AGENT_VISIBLE_STAGES)
    assert CATEGORY_PRECEDENCE[0] == "INFRA_FAILURE" and "ACCEPTED" in CATEGORY_PRECEDENCE and len(set(CATEGORY_PRECEDENCE)) == 9


def test_freeze_v3_changes_only_what_the_addendum_says():
    v2 = json.load(open("docs/research/ablation_freeze_2026-12-05.json", encoding="utf-8"))
    v3 = compute_freeze_v3(seal_code=False)
    for same in ("spec_packages", "spec_manifest_sha256", "heldout_suites_sha256", "validation_engine", "spec_builder_sha256", "run_order"):
        assert v3[same] == v2[same], same
    assert v3["aider"]["adapter_source_sha256"] == v2["aider"]["adapter_source_sha256"] and v3["aider"]["flags"] == v2["aider"]["flags"]
    assert (v2["aider"]["max_requests_per_attempt"], v3["aider"]["max_requests_per_attempt"], v3["aider"]["max_iterations"]) == (1, 3, 3)
    assert v3["freeze_version"] == "2026-12-18-v3" and v3["policy"]["sha256"] == policy_sha256()


def test_sealed_v3_freeze_matches_the_current_code_and_inputs():
    """Any edit to the orchestrator/runner/reporter/policy sources (or a frozen input) after sealing makes this fail on purpose."""
    from replaysmith.engine.repair.ablation_freeze import verify_freeze_v3
    st = json.load(open("docs/research/ablation_freeze_2026-12-18_v3.json", encoding="utf-8"))
    assert st["experiment_code_sealed"] is True and len(st["experiment_code_sha256"]) == 9
    assert verify_freeze_v3(st) == []
