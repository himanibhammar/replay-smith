"""Pull-request package for a demo run: a two-commit plan, the PR body and a leak check. Additive; it never pushes or contacts GitHub.

Commit 1 adds ONLY the synthesized regression test (CI is expected to go RED on the buggy base). Commit 2 applies the model patch (CI expected GREEN).
A mock run never carries a patch: the scripted reply is the evaluator-side reference fix, which must not reach a PR package."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

COST_LABEL = "locally computed, not Google-verified"
TEST_DIR = "tests/regression"
VALIDATION_ORDER = ["patch_inspection", "static_checks", "visible_test", "demoshop_suite", "failure_reproduction", "final_tree_secret_scan", "independent_suite"]
HUMAN_LINE = "AI-generated; human review required; ReplaySmith never merges."


def branch_name(scenario: str, when: Optional[datetime] = None) -> str:
    """``replaysmith/demo-<scenario>-<timestamp>``; a UTC timestamp, safe in a git ref."""
    if not re.fullmatch(r"[a-z0-9]{3,12}", scenario):
        raise ValueError("bad scenario id")
    t = (when or datetime.now(timezone.utc)).strftime("%y%m%d%H%M%S")
    return f"replaysmith/demo-{scenario}-{t}"


def test_path(scenario: str) -> str:
    """Named by the scenario id (hb002), never the benchmark bug id: a PR package is scanned like any other text for benchmark identifiers."""
    return f"{TEST_DIR}/test_replaysmith_{re.sub(r'[^a-z0-9]+', '_', scenario.lower()).strip('_')}.py"


def build_plan(*, scenario: str, title: str, branch: str, has_test: bool, has_patch: bool, origin: Optional[str]) -> dict:
    commits = []
    if has_test:
        commits.append({"n": 1, "kind": "regression_test", "message": f"test: add the ReplaySmith regression test for scenario {scenario} (fails on the current code)",
                        "add": [{"src": "regression_test.py", "dest": test_path(scenario)}], "ci_expected": "red"})
    if has_patch:
        commits.append({"n": 2, "kind": "patch", "message": f"fix: {title} (AI-generated patch, needs human review)", "patch": "patch.diff", "ci_expected": "green"})
    return {"branch": branch, "scenario": scenario, "title": title, "origin": origin, "dry_run": True, "commits": commits,
            "pr_title": f"[ReplaySmith demo] {title}", "pr_body": "PR_BODY.md", "base_branch": "set by the pusher (never main)",
            "note": "a mock run has no patch commit: the scripted reply is the evaluator-side reference fix" if origin == "mock" else "",
            "human_line": HUMAN_LINE}


def render_body(*, title: str, label: str, replay: dict, evidence: dict, analysis: dict, repair: dict, validation: dict, plan: dict, accepted: bool) -> str:
    ps = repair.get("patch_summary") or {}
    st = validation.get("stages") or {}
    rows = [f"| {k.replace('_', ' ')} | {st.get(k, 'not run')} |" for k in VALIDATION_ORDER]
    rt, loc = analysis.get("regression_test", {}), analysis.get("localization", {})
    cost = repair.get("cost_inr")
    cost_line = (f"INR {float(cost):.3f} for {repair.get('input_tokens')} input and {repair.get('output_tokens')} output tokens ({repair.get('thinking_tokens', 0)} thinking tokens reported), {COST_LABEL}."
                 if cost is not None else f"not applicable for this source ({COST_LABEL}).")
    commits = [f"{c['n']}. {c['message']} (CI expected {c['ci_expected']})" for c in plan["commits"]] or ["(no commits planned)"]
    b = replay.get("buggy", {})
    lines = [f"# {title}", "", f"> **{HUMAN_LINE}** {label}. Needs human review. Dry run: nothing was pushed or opened.", "",
             "## ReplaySmith evidence summary",
             f"- Failure reproduced on the buggy app: HTTP {b.get('http_status')} at `{b.get('failing_path')}` (fingerprint `{b.get('fingerprint_short')}`); not reproduced on the clean app.",
             f"- ReplaySmith evidence package: {evidence.get('estimated_tokens')} tokens, sections {evidence.get('sections')}, leak scan {evidence.get('leak_scan')}.",
             f"- Regression test: {rt.get('steps')} steps, fails on the buggy app {rt.get('buggy_runs_failed')}/5, passes on the clean app {rt.get('fixed_runs_passed')}/5.",
             f"- Localization: top ranked `{loc.get('top1')}` in a tie group of {loc.get('top_tie_group')} (a ranking interval, not a verdict).", "",
             "## Commits on this branch", *commits, "",
             "## Patch", f"- Files: {ps.get('files')}, +{ps.get('added')} / -{ps.get('removed')}, sha256 `{(ps.get('sha256') or 'n/a')[:12]}`", "",
             "## Independent validation (seven stages)", f"Verdict: **{validation.get('verdict')}**{'' if accepted else ' (not accepted: do not merge)'}", "",
             "| stage | verdict |", "| --- | --- |", *rows, "",
             "The independent suite runs evaluator-side; its contents are never shown here.", "",
             "## Cost", f"- Repair request: {cost_line}", "",
             "## Risks",
             "- The patch passed the checks above and may still be wrong in a way those checks do not cover; the independent suite was written by the same team that wrote the benchmark.",
             "- Supported targets are DemoShop, TaskBoard and demo-shop-l only; the repair agent ran on the host with network access limited to the budget proxy, which is weaker isolation than Docker.",
             "- CI on the sandbox repository is green on the buggy base until the regression test (commit 1) is added.",
             "- This is a demo. No claim is made that ReplaySmith evidence improves repair success: that study is in progress.", "",
             "## Approval", f"{HUMAN_LINE} A person must review this pull request and approve it.", ""]
    return "\n".join(lines)


def write_package(out_dir: Path, *, plan: dict, body: str, regression_test: Optional[Path], patch_text: Optional[str]) -> list:
    pr = out_dir / "pr"
    pr.mkdir(exist_ok=True)
    rels = []
    (pr / "PR_BODY.md").write_text(body, encoding="utf-8", newline="\n"); rels.append("pr/PR_BODY.md")
    (pr / "branch.txt").write_text(plan["branch"] + "\n", encoding="utf-8", newline="\n"); rels.append("pr/branch.txt")
    if regression_test is not None and regression_test.is_file():
        (pr / "regression_test.py").write_bytes(regression_test.read_bytes()); rels.append("pr/regression_test.py")
    if patch_text:
        (pr / "patch.diff").write_text(patch_text, encoding="utf-8", newline="\n"); rels.append("pr/patch.diff")
    (pr / "plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8", newline="\n"); rels.append("pr/plan.json")
    return rels


def check_clean(texts: dict, root: Path) -> list:
    """Findings (empty when clean). Key-like strings, user paths and benchmark markers are refused everywhere. The generated test may carry the synthesizer's generic
    'BUGGY VARIANT' docstring marker; the model patch may coincide with the reference fix (it is the model's own output)."""
    from replaysmith.demo.bundle import _PATH_LEAK
    from replaysmith.demo.events import scrub
    from replaysmith.engine.repair.spec_builder_v5 import scan_leaks_v5
    bad = []
    for name, text in texts.items():
        if scrub(text) != text or _PATH_LEAK.search(text):
            bad.append(f"{name}: key-like string or absolute user path"); continue
        for f in scan_leaks_v5(text, root):
            if name == "patch.diff" and "ground-truth files" in f:
                continue
            if name == "regression_test.py" and "BUGGY VARIANT" in f:
                continue
            bad.append(f"{name}: {f}")
    return bad
