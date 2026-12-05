import json
from pathlib import Path

import pytest

from replaysmith.engine.repair.ablation_freeze import (ARMS, RUN_ORDER_SEED, compute_freeze, planned_runs, run_order, verify_freeze)
from replaysmith.engine.validation.ground_truth import repo_root_from

ROOT = repo_root_from()
STORED = ROOT / "docs/research/ablation_freeze_2026-12-05.json"
HAVE_ASSETS = (ROOT / "storage/benchmarks/ablation_specs_27d/manifest.json").exists() and (ROOT / "storage/tools/aider-venv").exists()


def test_run_order_is_deterministic_complete_and_seed_sensitive():
    a = run_order(["BUG-001", "BUG-002", "BUG-003"], ARMS, 4)
    assert a == run_order(["BUG-003", "BUG-001", "BUG-002"], ARMS, 4)
    assert len(a) == len(set(a)) == planned_runs(3, 3, 4) == 36
    assert a != run_order(["BUG-001", "BUG-002", "BUG-003"], ARMS, 4, seed=RUN_ORDER_SEED + 1)
    assert sorted(a) == sorted((b, c, i) for b in ("BUG-001", "BUG-002", "BUG-003") for c in ARMS for i in range(1, 5))


@pytest.mark.skipif(not HAVE_ASSETS, reason="evaluator-side storage assets not present")
def test_stored_freeze_matches_recomputed_values():
    assert verify_freeze(json.loads(STORED.read_text(encoding="utf-8"))) == []


@pytest.mark.skipif(not HAVE_ASSETS, reason="evaluator-side storage assets not present")
def test_verify_freeze_detects_a_changed_input():
    f = json.loads(STORED.read_text(encoding="utf-8"))
    f["spec_packages"]["BUG-002/C1"] = "0" * 64
    assert verify_freeze(f) == ["spec_packages.BUG-002/C1"]
    f2 = json.loads(STORED.read_text(encoding="utf-8")); f2["aider"]["edit_format"] = "whole"
    assert verify_freeze(f2) == ["aider.edit_format"]
