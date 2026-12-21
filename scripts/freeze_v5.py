"""v5 freeze tool. DRY-RUN BY DEFAULT: lists exactly what would be hashed and the freeze it would write, writes nothing.

    python scripts/freeze_v5.py --phase pilot                      # dry run (default)
    python scripts/freeze_v5.py --phase main --k 5 --selection docs/research/v5_selection_record.json --dry-run
    python scripts/freeze_v5.py --phase pilot --write              # owner only: asks for a typed confirmation, then writes the freeze file

Never reads GEMINI_API_KEY, never contacts a network, never sends a model request. ``--write`` refuses unless the owner types the exact confirmation
sentence at the prompt (a pipe or a script cannot satisfy it: stdin must be a terminal).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "backend" / "src"))

from replaysmith.engine.experiment import freeze_v5 as FZ  # noqa: E402

CONFIRM = "I CONFIRM FREEZE {version}"


def describe(fz: dict) -> list[str]:
    lines = [f"freeze_version      : {fz['freeze_version']}   phase={fz['phase']}   study={fz['study']}",
             f"model / billing     : {fz['model']['id']} / {fz['model']['billing_mode']}",
             f"plan lock sha256    : {fz['plan_lock_sha256']}",
             f"run order           : seed {fz['run_order']['seed']}, bugs {fz['run_order']['bugs']}, arms {fz['run_order']['arms']}"]
    st = fz["studies"][fz["study"]]
    lines.append(f"study definition    : max_iterations={st['max_iterations']} feedback={st.get('feedback')} K={st.get('k')} purpose={st.get('purpose_tag')}")
    lines.append("sealed code files   :")
    lines += [f"   {k:34s} {v}" for k, v in sorted(fz["code_sha256"].items())]
    lines.append("spec packages (C0/C0R/C1 task text + file list hash):")
    lines += [f"   {k:14s} {v}" for k, v in sorted(fz["spec_packages"].items())]
    lines.append("candidate bug registry:")
    for b, d in sorted(fz["bugs"].items()):
        parts = [f"{k}={v[:12]}" for k, v in d.items() if k.endswith("sha256") and isinstance(v, str)]
        parts += [f"{k}[{len(v)}]" for k, v in d.items() if k.endswith("sha256") and isinstance(v, dict)]
        lines.append(f"   {b}: " + ", ".join(parts))
    lines.append(f"reference app tree  : {fz['reference_app_tree_sha256']}")
    lines.append(f"aider               : version {fz['aider']['version']}, edit_format {fz['aider']['edit_format']}, map_tokens {fz['aider']['map_tokens']}, flags {len(fz['aider']['flags'])}")
    lines.append(f"validation engine   : {json.dumps(fz['validation_engine'])[:200]}")
    pe, fx = fz["price_entry"], fz["fx_entry"]
    lines.append(f"price entry         : in ${pe['input_usd_per_mtok']}/M out ${pe['output_usd_per_mtok']}/M, verified_on {pe['verified_on']}, valid_until {pe['valid_until']}, status {pe['status']}")
    lines.append(f"                      source {pe['price_source_url']}")
    lines.append(f"fx entry            : {fx['usd_to_inr']} INR/USD, verified_on {fx['verified_on']}, status {fx['status']}, source {fx['source_url']}")
    lines.append(f"analysis rules      : PREREG_v5.md sha256 {fz['analysis_rules_sha256']}")
    lines.append(f"cost model          : {json.dumps(fz['cost_model'])}")
    for k in ("selection_record_sha256", "pilot_freeze_sha256", "k"):
        if k in fz:
            lines.append(f"{k:20s}: {fz[k]}")
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--phase", choices=["pilot", "main"], required=True)
    ap.add_argument("--dry-run", action="store_true", help="default; list what would be hashed, write nothing")
    ap.add_argument("--write", action="store_true", help="owner only: write the freeze file after a typed confirmation")
    ap.add_argument("--k", type=int, default=None, help="main phase: attempts per (bug, arm)")
    ap.add_argument("--selection", default=FZ.SELECTION_RECORD_REL)
    ap.add_argument("--pilot-freeze", default=None, help="main phase: the pilot freeze file this freeze follows")
    ap.add_argument("--model", default="gemini-3.8-flash")
    ap.add_argument("--billing-mode", default="paid", choices=["paid", "free_tier_shadow"])
    ap.add_argument("--version", default="")
    a = ap.parse_args(argv)
    today = date.today().isoformat()
    try:
        fz = FZ.compute_freeze_v5(a.phase, ROOT, version=a.version, model_id=a.model, billing_mode=a.billing_mode, k_main=a.k,
                                  selection_path=ROOT / a.selection if a.phase == "main" else None,
                                  pilot_freeze_path=Path(a.pilot_freeze) if a.pilot_freeze else None)
    except (ValueError, FileNotFoundError) as e:
        print(f"REFUSED: {e}")
        return 2
    print(f"== v5 freeze, phase {a.phase} (dry run unless --write) ==")
    print("\n".join(describe(fz)))
    target = FZ.default_freeze_path(ROOT, a.phase, today)
    if not a.write:
        print(f"\nDRY RUN: nothing written. Would write {target.relative_to(ROOT)}.")
        print("Freeze-day reminder: re-verify the price and FX from the official pages FIRST (scripts/v5_price_helper.py prints the URL and the fields).")
        return 0
    if target.exists():
        print(f"REFUSED: {target.name} already exists; a freeze is never overwritten (create a new dated version instead).")
        return 3
    if not sys.stdin.isatty():
        print("REFUSED: --write needs the owner at a terminal (stdin is not a TTY).")
        return 4
    want = CONFIRM.format(version=fz["freeze_version"])
    typed = input(f"\nType exactly '{want}' to write {target.name}: ").strip()
    if typed != want:
        print("REFUSED: confirmation text did not match; nothing written.")
        return 5
    target.write_text(json.dumps(fz, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(f"WROTE {target.relative_to(ROOT)}  sha256 {FZ.sha256_text_file(target)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
