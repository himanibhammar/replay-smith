"""Build and store the pre-registered C0/C1 specifications for the seeded DemoShop defects from REAL stored artifacts.

Run: ``python -m replaysmith.engine.repair.ablation_specs`` from the repo root. Output (agent-visible inputs only, no ground truth):
``storage/benchmarks/ablation_specs/<bug>/{C0,C1}.{json,txt}`` and ``manifest.json`` (hashes).
Titles are hand-written, symptom-level descriptions (pre-registered here, not derived from the fix).
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from replaysmith.engine.repair.evidence_loader import bundle_from_artifacts
from replaysmith.engine.repair.spec_builder import RepairSpecificationBuilder
from replaysmith.engine.validation.bugs import BUGS
from replaysmith.engine.validation.ground_truth import repo_root_from
from replaysmith.engine.validation.workspace import build_agent_workspace

TITLES = {"BUG-001": "Checkout fails with a server error when a coupon is applied",
          "BUG-002": "Cannot add the last available unit of a product to the cart",
          "BUG-003": "Product shows out of stock after a single purchase"}
TEST_FILES = {"BUG-001": "storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py",
              "BUG-002": "storage/benchmarks/validation/BUG-002/visible_synth.py",
              "BUG-003": "storage/benchmarks/validation/BUG-003/visible_synth.py"}


def build_all(root: Path | None = None, out: Path | None = None) -> dict:
    root = root or repo_root_from()
    out = out or root / "storage/benchmarks/ablation_specs"
    ws = Path(tempfile.mkdtemp(prefix="spec_ws_")) / "w"
    build_agent_workspace(ws)
    pool = sorted(p.relative_to(ws).as_posix() for p in (ws / "src/demo_shop/services").glob("*.py") if p.name != "__init__.py")
    loc = json.loads((root / "storage/benchmarks/localization/loc_demoshop_bug001_report.json").read_text(encoding="utf-8"))
    builder, manifest = RepairSpecificationBuilder(root), {}
    for bid, bug in BUGS.items():
        pr = json.loads((root / "storage/benchmarks/ground_truth" / bid / "pipeline_results.json").read_text(encoding="utf-8"))
        ev = bundle_from_artifacts(root / bug.har, pr, root / TEST_FILES[bid], pool, TITLES[bid], loc if bid == "BUG-001" else None)
        for c in ("C0", "C1"):
            s = builder.build(ev, c)
            d = out / bid
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{c}.json").write_text(json.dumps(s.as_dict(), indent=1), encoding="utf-8")
            (d / f"{c}.txt").write_text(s.task_message, encoding="utf-8")
            manifest[f"{bid}/{c}"] = {"estimated_tokens": s.estimated_tokens, "budget": s.budget_tokens, "hash": s.content_hash,
                                      "sections": s.sections, "dropped": s.dropped_sections}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


TEST_FILES_27D = {"BUG-001": TEST_FILES["BUG-001"],                    # canonical regression test, unchanged
                  "BUG-002": "storage/benchmarks/validation/BUG-002/visible_synth_27d.py",
                  "BUG-003": "storage/benchmarks/validation/BUG-003/visible_synth_27d.py"}


def build_all_27d(root: Path | None = None, out: Path | None = None) -> dict:
    """27D version: C0/C1/C2. C0/C1 use the discriminating 27D visible tests (BUG-002/003) and 27D pipeline results;
    BUG-001 inputs are identical to 27C, so its C0/C1 hashes must equal the 27C ones. C2 = C1 with the evaluator's
    defect LOCATION (file + function, never the fix) in place of the localization section. Written to a NEW directory."""
    from replaysmith.engine.validation.evidence_validity import defect_truth
    root = root or repo_root_from()
    out = out or root / "storage/benchmarks/ablation_specs_27d"
    tmp = Path(tempfile.mkdtemp(prefix="spec27d_"))
    ws = build_agent_workspace(tmp / "w")
    pool = sorted(p.relative_to(ws).as_posix() for p in (ws / "src/demo_shop/services").glob("*.py") if p.name != "__init__.py")
    loc = json.loads((root / "storage/benchmarks/localization/loc_demoshop_bug001_report.json").read_text(encoding="utf-8"))
    builder, manifest = RepairSpecificationBuilder(root), {}
    for bid, bug in BUGS.items():
        pr_name = "pipeline_results.json" if bid == "BUG-001" else "pipeline_results_27d.json"
        pr = json.loads((root / "storage/benchmarks/ground_truth" / bid / pr_name).read_text(encoding="utf-8"))
        ev = bundle_from_artifacts(root / bug.har, pr, root / TEST_FILES_27D[bid], pool, TITLES[bid], loc if bid == "BUG-001" else None)
        buggy = build_agent_workspace(tmp / f"b_{bid}", bug_patch=(root / bug.inject_patch) if bug.inject_patch else None)
        t = defect_truth(root, bid, buggy)
        ev.oracle_location = {"file": t["file"], "function": t["function"]}
        for c in ("C0", "C1", "C2"):
            s = builder.build(ev, c)
            d = out / bid
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{c}.json").write_text(json.dumps(s.as_dict(), indent=1), encoding="utf-8")
            (d / f"{c}.txt").write_text(s.task_message, encoding="utf-8")
            manifest[f"{bid}/{c}"] = {"estimated_tokens": s.estimated_tokens, "budget": s.budget_tokens, "hash": s.content_hash,
                                      "sections": s.sections, "dropped": s.dropped_sections}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    for k, v in build_all().items():
        print(k, v["estimated_tokens"], "/", v["budget"], v["hash"][:12], "dropped", v["dropped"])
