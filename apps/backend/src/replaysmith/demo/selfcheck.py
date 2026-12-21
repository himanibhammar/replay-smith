"""Read-only facts for the demo preflight: golden bundle integrity and the three canonical hashes. Prints one JSON object; reads no environment variable, makes no network call."""
from __future__ import annotations

import hashlib
import json
import sys

from replaysmith.demo import bundle as B
from replaysmith.demo.e2e import repo_root
from replaysmith.demo.scenarios import SCENARIOS

CANONICAL = {
    "bug001_source": ("demo-shop/src/demo_shop/services/checkout_service.py", "8c32eda938ae1f2c1588d351a2b4e2042267c6f93ee09e06726031e7b04c76ee"),
    "canonical_regression_test": ("storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py",
                                  "f0a0cd6c808aa839604edb394ca9096bfd90d6970dfd6d090a1c133984776f67"),
    "localization_report": ("storage/benchmarks/localization/loc_demoshop_bug001_report.json", "fb592fa7ae7e255d206a8f18a01b5ce2dd62745a6d8118311d8a699be4253a2a"),
}


def facts() -> dict:
    root = repo_root()
    bundles = []
    for sid in sorted(SCENARIOS):
        for origin in B.ORIGINS:
            p = B.path_for(root, sid, origin)
            if not p.is_file():
                continue
            try:
                b = json.loads(p.read_text(encoding="utf-8"))
                ok = b.get("format") == B.FORMAT and b.get("bundle_sha256") == B.bundle_sha256(b)
                bundles.append({"scenario": sid, "origin": origin, "file": p.name, "ok": ok, "sha256_short": str(b.get("bundle_sha256"))[:12]})
            except Exception as e:                       # noqa: BLE001 - report, never raise
                bundles.append({"scenario": sid, "origin": origin, "file": p.name, "ok": False, "error": str(e)[:80]})
    canon = {}
    for k, (rel, want) in CANONICAL.items():
        f = root / rel
        got = hashlib.sha256(f.read_bytes()).hexdigest() if f.is_file() else None
        canon[k] = {"ok": got == want, "sha256_short": (got or "missing")[:12]}
    return {"bundles": bundles, "real_bundle_for_every_scenario": all(any(x["scenario"] == s and x["origin"] == "real" and x["ok"] for x in bundles) for s in SCENARIOS),
            "all_bundles_ok": all(x["ok"] for x in bundles) and bool(bundles), "private_patch_sidecar": {s: bool(B.private_diff(root, s)) for s in SCENARIOS}, "canonical": canon,
            "canonical_ok": all(v["ok"] for v in canon.values())}


if __name__ == "__main__":
    print(json.dumps(facts()))
    sys.exit(0)
