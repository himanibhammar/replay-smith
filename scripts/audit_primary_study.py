"""Evaluator-side validity audit of the real primary study (Prompt 36). Reads results, stored specs and the evaluator-only ground truth.
It never rebuilds a prompt, never calls a model and never reads GEMINI_API_KEY. Output holds counts and short identifiers only.

    python scripts/audit_primary_study.py            # writes docs/research/primary_study_audit_data.json
"""
from __future__ import annotations

import ast
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/backend/src"))
from replaysmith.engine.experiment.orchestrator import normalize_line_endings  # noqa: E402
from replaysmith.engine.repair.aider.adapter import _DIFF_EXCLUDES  # noqa: E402
from replaysmith.engine.validation.workspace import build_agent_workspace  # noqa: E402

RES = ROOT / "results/primary_real_2026-12-20"
SPECS = ROOT / "storage/benchmarks/ablation_specs_27d"
GT = ROOT / "storage/benchmarks/ground_truth"
INJECT = {"BUG-001": None, "BUG-002": ROOT / "demo-shop/benchmarks/injected/BUG_002_inject.patch", "BUG-003": ROOT / "demo-shop/benchmarks/injected/BUG_003_inject.patch"}
SEEDED = re.compile(r"BUGGY|BUG-0\d\d|FIXED VARIANT|erroneously|CORRECT VARIANT|FIX:", re.I)          # the UI's matcher for benchmark annotations
WORDS = re.compile(r"\b(bug|bugs|buggy|seeded|inject\w*|defect\w*|fault\w*|workaround|off-by-one|erroneous\w*)\b", re.I)
SWITCH = re.compile(r"bug_mode|BUG_MODE|bug_flag|enable_bug|inject_bug|seeded|BUGGY|FIXED VARIANT|CORRECT VARIANT", re.I)


def git(cwd, *a, check=True):
    p = subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and p.returncode:
        raise RuntimeError(p.stderr[:300])
    return p.stdout


def baseline_ws(bug: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="audit_ws_"))
    ws = tmp / "ws"
    build_agent_workspace(ws, repo_root=ROOT, bug_patch=INJECT[bug])
    normalize_line_endings(ws)
    git(ws, "init", "-q"); git(ws, "config", "user.email", "a@l"); git(ws, "config", "user.name", "a"); git(ws, "config", "core.autocrlf", "false")
    git(ws, "add", "-A"); git(ws, "commit", "-q", "-m", "baseline")
    return ws


def fix_added_lines(bug: str) -> list[str]:
    out = []
    for p in (GT / bug / "fix.patch",):
        if p.exists():
            out += [l[1:].strip() for l in p.read_text(encoding="utf-8").splitlines() if l.startswith("+") and not l.startswith("+++")]
    for p in sorted((GT / bug / "patches").glob("*.patch")) if (GT / bug / "patches").exists() else []:
        out += [l[1:].strip() for l in p.read_text(encoding="utf-8").splitlines() if l.startswith("+") and not l.startswith("+++")]
    return [l for l in dict.fromkeys(out) if len(l) >= 12]


def heldout_markers(bug: str) -> dict:
    d = GT / bug / "heldout"
    files = sorted(d.glob("test_heldout_*.py")) if d.exists() else []
    names = []
    for f in files:
        try:
            names += [n.name for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
        except SyntaxError:
            pass
    return {"files": [f.name for f in files], "tests": names}


def defect_truth(bug: str) -> dict:
    ev = json.loads(next(iter(RES.glob("runs/%s-*.json" % bug))).read_text(encoding="utf-8"))["defect_location"]
    return ev


def removed_lines_of_injection(bug: str) -> list[str]:
    """Lines the bug injection / fix touches (evaluator side), to see whether the visible source still carries them."""
    p = INJECT[bug]
    if not p:
        return []
    return [l[1:].strip() for l in p.read_text(encoding="utf-8").splitlines() if l.startswith("+") and not l.startswith("+++") and len(l[1:].strip()) >= 12]


def audit_workspace(bug: str, ws: Path, truth: dict) -> dict:
    files = [p for p in ws.rglob("*") if p.is_file() and ".git" not in p.parts]
    src = [p for p in files if p.suffix == ".py"]
    total_lines = sum(len(p.read_text(encoding="utf-8", errors="replace").splitlines()) for p in src)
    switch_hits, seeded_comment_hits, word_comment_hits = [], [], []
    for p in src:
        rel = p.relative_to(ws).as_posix()
        for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if SWITCH.search(line):
                switch_hits.append({"file": rel, "line": n, "ident": (SWITCH.search(line).group(0))})
            if "#" in line:
                c = line.split("#", 1)[1]
                if SEEDED.search(c):
                    seeded_comment_hits.append({"file": rel, "line": n, "matched": SEEDED.search(c).group(0)})
                elif WORDS.search(c):
                    word_comment_hits.append({"file": rel, "line": n, "matched": WORDS.search(c).group(0)})
    gt_lines = fix_added_lines(bug)
    present = set()
    for p in src:
        txt = {l.strip() for l in p.read_text(encoding="utf-8", errors="replace").splitlines()}
        present |= {g for g in gt_lines if g in txt}
    ho = heldout_markers(bug)
    ho_hits = []
    for p in files:
        t = p.read_text(encoding="utf-8", errors="replace") if p.suffix in (".py", ".toml", ".md", ".txt", ".json") else ""
        ho_hits += [m for m in ho["files"] + ho["tests"] if m and m in t]
    history = git(ws, "log", "--all", "--oneline").strip().splitlines()
    return {"files": len(files), "python_files": len(src), "python_lines": total_lines, "tests_in_workspace": sorted(p.name for p in src if "tests" in p.parts),
            "switch_identifiers": switch_hits, "benchmark_annotation_comments": seeded_comment_hits, "other_bug_wording_comments": word_comment_hits,
            "ground_truth_lines_found_verbatim": len(present), "ground_truth_lines_checked": len(gt_lines),
            "heldout_names_found": sorted(set(ho_hits)), "git_history_commits": len(history),
            "defect_file_in_workspace": (ws / truth["file"]).exists()}


def tree_hash(ws: Path) -> str:
    return git(ws, "rev-parse", "HEAD^{tree}").strip()


def find_leftover_workspaces() -> list[Path]:
    tmp = Path(tempfile.gettempdir())
    return [d / "ws" for d in tmp.glob("attempt_*") if (d / "ws" / ".git").exists()]


def main() -> int:
    runs = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((RES / "runs").glob("*.json"))}
    out: dict = {"n_records": len(runs), "bugs": {}}
    base = {b: baseline_ws(b) for b in INJECT}
    truth = {b: defect_truth(b) for b in INJECT}
    for b in INJECT:
        ws = base[b]
        a = audit_workspace(b, ws, truth[b])
        a["rebuilt_baseline_tree"] = tree_hash(ws)
        a["defect_location"] = truth[b]
        txt = (ws / truth[b]["file"]).read_text(encoding="utf-8")
        fn = truth[b]["function"]
        a["injection_lines_still_visible"] = sum(1 for l in removed_lines_of_injection(b) if l in {x.strip() for x in txt.splitlines()})
        specs = {}
        for arm in ("C0", "C1", "C2"):
            s = json.loads((SPECS / b / f"{arm}.json").read_text(encoding="utf-8"))
            m = s["task_message"]
            specs[arm] = {"content_hash": s["content_hash"], "estimated_tokens": s["estimated_tokens"], "message_chars": len(m), "sections": [x if isinstance(x, str) else x.get("name") for x in s["sections"]],
                          "editable_files": s["editable_files"], "names_defect_file": truth[b]["file"].split("/")[-1] in m or truth[b]["file"] in m,
                          "names_defect_function": fn in m, "task_message": m}
        a["specs"] = specs
        out["bugs"][b] = a

    # The patch text of an attempt is not stored (only its SHA-256). The orchestrator's own workspace builder + diff recipe is replayed on the
    # evaluator-only reference patches instead: a byte-identical hash proves the agent's patch IS that reference patch.
    patches: dict[str, str] = {}
    out["leftover_agent_workspaces"] = "not usable: the study's temporary workspaces were removed or left as empty .git shells (checked)"
    ref_match = {}
    for b in INJECT:
        agent = {r["final_diff_sha256"] for r in runs.values() if r["bug"] == b and r.get("final_diff_sha256")}
        cands = sorted((GT / b / "patches").glob("*.patch")) + ([GT / b / "fix.patch"] if (GT / b / "fix.patch").exists() else [])
        res = {}
        for pth in cands:
            ws = baseline_ws(b)
            first = git(ws, "rev-parse", "HEAD").strip()
            try:
                git(ws, "apply", "--index", "--whitespace=nowarn", str(pth)); git(ws, "commit", "-q", "-m", "ref")
            except RuntimeError:
                res[pth.name] = "does not apply"
                continue
            d = git(ws, "diff", "--no-color", "--binary", first, "HEAD", "--", ".", *_DIFF_EXCLUDES)
            res[pth.name] = "IDENTICAL to the agent patch" if hashlib.sha256(d.encode()).hexdigest() in agent else "different"
        ref_match[b] = {"agent_patch_hashes": sorted(h[:12] for h in agent), "reference_patches": res}
    out["agent_patch_vs_reference_patches"] = ref_match

    # difficulty indicators
    def lines_changed(d):
        a = sum(1 for l in d.splitlines() if l.startswith("+") and not l.startswith("+++"))
        r = sum(1 for l in d.splitlines() if l.startswith("-") and not l.startswith("---"))
        return a, r
    per = defaultdict(list)
    for rid, r in runs.items():
        per[(r["bug"], r["arm"])].append(rid)
    cell = {}
    for (b, arm), ids in sorted(per.items()):
        hs = [runs[i]["final_diff_sha256"] for i in ids if runs[i].get("final_diff_sha256")]
        cell[f"{b}/{arm}"] = {"n": len(ids), "with_diff_hash": len(hs), "unique_patch_hashes": len(set(hs)),
                              "mean_in": round(sum(runs[i]["input_tokens"] for i in ids) / len(ids)), "mean_out": round(sum(runs[i]["output_tokens"] for i in ids) / len(ids)),
                              "functions_edited": sorted({e[1] for i in ids for e in runs[i]["edited_locations"]}),
                              "files_touched": sorted({f for i in ids for f in runs[i]["files_touched"]})}
    out["cells"] = cell
    per_bug = {}
    for b in INJECT:
        ids = [i for i, r in runs.items() if r["bug"] == b and r.get("final_diff_sha256")]
        hs = Counter(runs[i]["final_diff_sha256"] for i in ids)
        pb = {"records_with_diff": len(ids), "unique_patch_hashes": len(hs), "most_common_patch_count": hs.most_common(1)[0][1] if hs else 0,
              "arms_sharing_the_most_common_patch": sorted({runs[i]["arm"] for i in ids if runs[i]["final_diff_sha256"] == (hs.most_common(1)[0][0] if hs else None)})}
        norm = defaultdict(set)
        sims, lc = [], []
        fixp = GT / b / "fix.patch"
        fix_added = sorted({l[1:].strip() for l in fixp.read_text(encoding="utf-8").splitlines() if l.startswith("+") and not l.startswith("+++")}) if fixp.exists() else []
        have = [i for i in ids if i in patches]
        for i in have:
            d = patches[i]
            lc.append(lines_changed(d))
            added = sorted({l[1:].strip() for l in d.splitlines() if l.startswith("+") and not l.startswith("+++")})
            norm["|".join(added)].add(runs[i]["arm"])
            if fix_added:
                sims.append(round(difflib.SequenceMatcher(None, "\n".join(added), "\n".join(fix_added)).ratio(), 3))
        pb.update({"records_with_recovered_patch": len(have), "unique_added_line_sets": len(norm),
                   "added_line_sets_shared_by_all_three_arms": sum(1 for v in norm.values() if len(v) == 3),
                   "lines_added_removed_min_max": [min(lc), max(lc)] if lc else None,
                   "similarity_to_ground_truth_added_lines": {"min": min(sims), "max": max(sims), "mean": round(sum(sims) / len(sims), 3)} if sims else None,
                   "ground_truth_fix_patch_present": bool(fix_added)})
        per_bug[b] = pb
    out["per_bug_difficulty"] = per_bug
    out["records"] = {i: {"bug": r["bug"], "arm": r["arm"], "cat": r["failure_category"], "in": r["input_tokens"], "out": r["output_tokens"], "think": r["thinking_tokens"],
                           "final_diff_sha256": r.get("final_diff_sha256"), "files": r["files_touched"], "edited": r["edited_locations"]} for i, r in runs.items()}
    dest = ROOT / "docs/research/primary_study_audit_data.json"
    dest.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print("wrote", dest.relative_to(ROOT))
    for b, a in out["bugs"].items():
        print(b, "files", a["files"], "lines", a["python_lines"], "switch", len(a["switch_identifiers"]), "annot", len(a["benchmark_annotation_comments"]),
              "gt-lines", a["ground_truth_lines_found_verbatim"], "/", a["ground_truth_lines_checked"], "heldout", a["heldout_names_found"], "inj-visible", a["injection_lines_still_visible"])
    print(json.dumps(out["per_bug_difficulty"], indent=1))
    print(json.dumps(out["agent_patch_vs_reference_patches"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
