"""Prompt 30 Task 6 (fast parts): rehearsal design, isolation from the real adapters, line-ending normalisation."""
import json
import subprocess
import sys
from pathlib import Path

from replaysmith.engine.experiment import rehearsal as R
from replaysmith.engine.experiment.orchestrator import normalize_line_endings
from replaysmith.engine.repair.ablation_freeze import run_order

SRC = Path(__file__).resolve().parents[1] / "src" / "replaysmith"
ROOT = R.repo_root_from()


def test_design_covers_every_category_and_all_18_runs_with_non_adjacent_infra():
    assert len(R.DESIGN) == 18
    cats = {v[1] for v in R.DESIGN.values()}
    assert cats == {"ACCEPTED", "OVERFIT", "WRONG_LOGIC", "WRONG_LOCATION", "SCOPE_VIOLATION", "MALFORMED_EDIT", "NO_EDIT", "INFRA_FAILURE"}
    assert {v[0] for v in R.DESIGN.values()} <= set(R.behaviours(ROOT))
    order = [f"{b}-{a}-a{i}" for b, a, i in run_order(["BUG-001", "BUG-002", "BUG-003"], ("C0", "C1", "C2"), 2, 270512)]
    assert not R.infra_runs_adjacent(order)                     # otherwise the runner's 2-consecutive-INFRA stop would end the rehearsal
    beh = R.behaviours(ROOT)
    assert any("timeout" in k for k in beh) and any("429" in k for k in beh) and "malformed" in beh and "no_edit" in beh and "scope" in beh
    assert [v[0] for k, v in R.DESIGN.items() if k[0] == "BUG-001"].count("correct") == 1


def test_scripted_correct_fix_is_a_well_formed_aider_edit():
    t = R.udiff_to_edit(R.gt_patch(ROOT, "BUG-002", "correct_fix"))
    assert t.startswith("src/demo_shop/services/cart_service.py\n```python\n<<<<<<< SEARCH\n") and t.count("=======") == 1 and t.rstrip().endswith("```")
    assert "if target_quantity >= product.stock_quantity:" in t.split("=======")[0] and "if target_quantity > product.stock_quantity:" in t.split("=======")[1]


def test_real_upstream_adapters_cannot_import_or_read_ground_truth():
    for name in ("engine/budget/upstreams.py", "engine/budget/proxy.py", "engine/budget/manager.py", "engine/budget/config.py", "engine/budget/ledger.py"):
        src = (SRC / name).read_text(encoding="utf-8")
        for needle in ("ground_truth", "heldout", "rehearsal", "benchmarks"):
            assert needle not in src, (name, needle)
    code = ("import sys, replaysmith.engine.budget.upstreams as u, replaysmith.engine.budget.proxy as p; "
            "bad=[m for m in sys.modules if 'rehearsal' in m or 'ground_truth' in m or 'experiment' in m]; print(bad)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={**__import__("os").environ, "PYTHONPATH": str(SRC.parent)}).stdout.strip()
    assert out == "[]", out


def test_only_the_rehearsal_module_scripts_replies_from_ground_truth():
    for p in (SRC / "engine" / "experiment").glob("*.py"):
        txt = p.read_text(encoding="utf-8")
        if p.name in ("rehearsal.py", "rehearsal_v5.py"):          # the two rehearsal modules (evaluator-side mock scripting); nothing else may touch reference or wrong patches
            assert "ground_truth" in txt
        elif p.name not in ("orchestrator.py", "checks.py"):     # orchestrator/checks are evaluator-side scorers (defect location, held-out), never model-facing
            assert "patches" not in txt or p.name == "policy.py"


def test_rehearsal_output_is_stored_apart_from_research_results():
    results, ledger = R.rehearsal_dirs(ROOT, "x")
    assert "storage" in results.parts and "rehearsal" in results.parts and "results" == results.parts[-1] and ROOT / "results" not in results.parents
    assert ledger.parts[-1] == "ledger" and "storage" in ledger.parts


def test_verify_compares_records_with_the_design(tmp_path, monkeypatch):
    res = tmp_path / "storage" / "rehearsal" / "x" / "results" / "runs"
    res.mkdir(parents=True)
    for rid, cat in (("BUG-002-C1-a1", "ACCEPTED"), ("BUG-001-C0-a1", "WRONG_LOGIC"), ("BUG-002-C1-a2", "INCOMPLETE")):
        (res / f"{rid}.json").write_text(json.dumps({"run_id": rid, "failure_category": cat, "plumbing_only": True}))
    monkeypatch.setattr(R, "repo_root_from", lambda: tmp_path)
    v = R.verify("x")
    assert v["n"] == 2 and v["mismatches"] == 1 and v["all_plumbing_only"] is True and v["incomplete_by_design"] == ["BUG-002-C1-a2"]


def test_workspace_line_endings_are_normalised_to_lf(tmp_path):
    (tmp_path / "a.py").write_bytes(b"x = 1\r\ny = 2\r\n")
    (tmp_path / "b.bin").write_bytes(b"\r\n\x00")
    assert normalize_line_endings(tmp_path) == 1 and (tmp_path / "a.py").read_bytes() == b"x = 1\ny = 2\n" and (tmp_path / "b.bin").read_bytes() == b"\r\n\x00"
