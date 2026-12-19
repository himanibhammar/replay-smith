"""Read-only views for the Algorithm Lab, tests, localization, repair, delivery and report screens (phases 5 to 8).

Every datum comes from a stored artifact (path, mtime and short sha256 attached), from the per-candidate traces recorded by scripts/record_lab_traces.py, or from the
run record. Ground truth is never read: `known_defect`, `tie_aware`, `known_defect_evaluation`, held-out and fix directories are not opened. Nothing here executes code,
calls a model or writes anywhere."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from replaysmith.workspace_api import budget as budget_mod
from replaysmith.workspace_api import research, stored
from replaysmith.workspace_api.config import ROOT
from replaysmith.workspace_api.runs import RunStore

TRACE_DIR = ROOT / "storage/research/lab_traces/canonical"
COMPARISON = ROOT / "storage/research/minimization_comparison"
CANON_HAR = ROOT / stored.BUGS["BUG-001"]["har"]
LOC_REPORT = ROOT / "storage/benchmarks/localization/loc_demoshop_bug001_report.json"
CANON_TEST = ROOT / "storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py"
CI_TEMPLATE = ROOT / "demo-shop/.github/workflows/ci.yml"
SRC_ROOT = ROOT / "demo-shop/src"
ALGS = {
    "replaydd": {"label": "ReplayDD (v1 graph)", "status": "default", "note": "The project's own algorithm. ReplayDD v2 failed its pre-registered adoption rule and is not adopted."},
    "ddmin": {"label": "ddmin", "status": "baseline", "note": "Classic delta debugging baseline."},
    "probdd": {"label": "ProbDD", "status": "baseline", "note": "Our own re-implementation of probabilistic delta debugging, not the reference implementation."},
    "cdd_lite": {"label": "cdd_lite", "status": "experimental", "note": "Our own re-implementation inspired by dependency-guided reduction, not the published CDD tool. Experimental and opt-in."},
}
LABELS = {"SETUP": "Essential", "NOISE": "Noise", "UNCLEAR": "Unclear"}
SEEDED = re.compile(r"BUGGY|BUG-0\d\d|FIXED VARIANT|erroneously|CORRECT VARIANT|FIX:", re.I)
MAX_SRC = 80_000


def _ref(p: Path) -> dict:
    b = p.read_bytes()
    return {"path": p.relative_to(ROOT).as_posix(), "mtime": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat(timespec="seconds"), "sha256_short": hashlib.sha256(b).hexdigest()[:12]}


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


PLACEHOLDER = "# [seeded-bug annotation hidden by the UI]"


def hide_seeded_lines(lines: list[str]) -> list[str]:
    """Comments and log strings that annotate the seeded bug are the ground truth of the benchmark; the UI never shows them. A comment line that continues a hidden
    comment (consecutive `#` lines) is hidden too, because the explanation often runs over several lines."""
    out, prev_hidden_comment = [], False
    for line in lines:
        is_comment = line.lstrip().startswith("#")
        if SEEDED.search(line) or (is_comment and prev_hidden_comment):
            indent = line[: len(line) - len(line.lstrip())]
            out.append(indent + PLACEHOLDER)
            prev_hidden_comment = is_comment
        else:
            out.append(line)
            prev_hidden_comment = False
    return out


def hide_seeded(line: str) -> str:
    return hide_seeded_lines([line])[0]


CRED_LINE = re.compile(r"pass(word|wd)|secret|token|api_?key", re.I)
QUOTED = re.compile(r"(['\"])([^'\"\s]{6,})\1")


def redact_credential_literals(src: str) -> str:
    """Served copies of test sources never show credential literals (the demo accounts' passwords are the reference app's test credentials, but the UI shows no password). Environment variable names
    (ALL_CAPS) are kept. The file on disk is not changed, so its hash still identifies it."""
    out = []
    for line in src.splitlines():
        if CRED_LINE.search(line):
            line = QUOTED.sub(lambda m: m.group(0) if re.fullmatch(r"[A-Z0-9_]+", m.group(2)) or not re.search(r"[A-Za-z]", m.group(2)) or not (re.search(r"\d", m.group(2)) or "!" in m.group(2)) else f"{m.group(1)}[credential redacted]{m.group(1)}", line)
        out.append(line)
    return "\n".join(out) + ("\n" if src.endswith("\n") else "")


def _run_bug(run: dict):
    bug = run["inputs"].get("bug_id")
    return bug if bug in stored.BUGS else None


def _is_canonical_har(run: dict) -> bool:
    h = (run["inputs"].get("har") or {}).get("sha256")
    return bool(h) and CANON_HAR.is_file() and h == _sha(CANON_HAR)


def _results(bug: str) -> dict:
    g = ROOT / "storage/benchmarks/ground_truth" / bug
    pr = json.loads((g / "pipeline_results.json").read_text(encoding="utf-8"))
    f27 = g / "pipeline_results_27d.json"
    return {"pr": pr, "pr27": json.loads(f27.read_text(encoding="utf-8")) if f27.is_file() else {}, "g": g}


def caveats(stage: str) -> list[dict]:
    return research.stage_caveats().get(stage, [])


# ---------------------------------------------------------------- lab (global)
def lab_index() -> dict:
    out = {"algorithms": [], "comparison": None, "traces": None}
    sp = COMPARISON / "summary.json"
    summary = json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else None
    idx = TRACE_DIR / "index.json"
    traces = json.loads(idx.read_text(encoding="utf-8")) if idx.is_file() else None
    for a, m in ALGS.items():
        s = (summary or {}).get("algorithms", {}).get(a)
        out["algorithms"].append({"id": a, **m, "trace_recorded": bool(traces and a in traces["algorithms"]),
                                  "stats": None if not s else {k: {"median": s[k]["median"], "q1": s[k]["q1"], "q3": s[k]["q3"], "n": s[k]["n"]} for k in ("evaluations", "dependency_violating", "invalid_by_outcome", "final_length")},
                                  "minimality": None if not summary else summary["minimality"].get(a)})
    if summary:
        out["comparison"] = {"n_workflows": summary["n_workflows_complete"], "source": _ref(sp), "results_sha256_short": summary["results_sha256"][:12], "meta": summary["meta"],
                             "paired": summary.get("paired"), "notes": ["ReplayDD v2 failed its pre-registered adoption rule on development and final data; it is not adopted.",
                                                                       "cdd_lite is our own re-implementation and is experimental and opt-in; it is not the published CDD tool.",
                                                                       "N is small (21 synthetic DemoShop workflows, generator-built); results are descriptive, not general performance.",
                                                                       "ReplayDD pins the failing request and the baselines do not: a confound declared in the pre-registration."],
                             "doc": "storage/research/minimization_comparison/summary.md"}
    if traces:
        out["traces"] = {"workflow": "canonical 9-request DemoShop workflow", "index": _ref(idx), "code_commit": traces["code_commit"], "har_sha256_short": traces["har_sha256"][:12]}
    return out


def lab_trace(alg: str) -> dict:
    if alg not in ALGS:
        raise KeyError(alg)
    p = TRACE_DIR / f"{alg}.json"
    if not p.is_file():
        return {"algorithm": alg, "recorded": False, "reason": "trace not recorded"}
    d = json.loads(p.read_text(encoding="utf-8"))
    return {"recorded": True, "meta": {**ALGS[alg], "id": alg}, "source": _ref(p), "trace": d}


# ---------------------------------------------------------------- per analysis
def algorithms(store: RunStore, run_id: str) -> dict:
    run = store.get(run_id)
    bug = _run_bug(run)
    out = {"run_id": run_id, "minimization": {"available": False, "reason": "trace not recorded for this workflow. Candidate-level traces exist only for the canonical DemoShop workflow."},
           "necessity": {"available": False, "reason": "The necessity stage was not run for this analysis."}, "dependency": run["stages"].get("dependency_inference", {}).get("summary") or None,
           "caveats": {"minimization": caveats("minimization"), "necessity": caveats("necessity"), "synthesis": caveats("synthesis")}}
    if bug == "BUG-001" or _is_canonical_har(run):
        out["minimization"] = {"available": True, "workflow": "canonical 9-request DemoShop workflow", "same_workflow": True if bug == "BUG-001" else "same HAR hash as the canonical workflow",
                               "algorithms": [{"id": a, **m, "recorded": (TRACE_DIR / f"{a}.json").is_file()} for a, m in ALGS.items()]}
    if bug:
        r = _results(bug)["pr"]
        n = r.get("necessity")
        if n:
            ints = r.get("interactions", [])
            rows = []
            for k, label in n["roles"].items():
                i = int(k[1:])
                rows.append({"index": i, "interaction": ints[i] if i < len(ints) else k, "engine_label": label, "class": LABELS.get(label, "Unclear")})
            out["necessity"] = {"available": True, "rows": rows, "experiments": n["experiments"], "source": _ref(_results(bug)["g"] / "pipeline_results.json"),
                                "note": "TRIGGER is retired and is never shown. The engine's SETUP label is shown as Essential. Per-experiment records (candidate workflow and replay result) were not stored, so only the label and the number of experiments are available. Deleting a step and seeing the failure persist or vanish is not proof of cause."}
        rp = r.get("replaydd")
        if rp:
            out["minimization_summary"] = {"original": rp["original"], "minimized": rp["minimized"], "evaluations": rp["evaluations"], "oracle_executions": rp["oracle_executions"], "is_1_minimal": rp["is_1_minimal"],
                                          "target_failures": rp["target_failures"], "different_failures": rp["different_failures"], "invalid_avoided": rp["invalid_avoided"], "source": _ref(_results(bug)["g"] / "pipeline_results.json")}
    return out


def tests_view(store: RunStore, run_id: str) -> dict:
    run = store.get(run_id)
    bug = _run_bug(run)
    base = {"run_id": run_id, "caveats": caveats("synthesis"), "graph_note": "Regression-test synthesis is evaluated with the v1 value graph only. The v2 graph leaves unresolved {{value...}} placeholders in request URLs and is not compatible."}
    if not bug:
        return {**base, "available": False, "reason": "Regression-test synthesis was not run for this analysis (live runs stop after ingestion and replay)."}
    r = _results(bug)
    syn27, syn = r["pr27"].get("synthesis"), r["pr"].get("synthesis")
    s = syn27 or syn
    if not s:
        return {**base, "available": False, "reason": "No stored synthesis result for this bug."}
    t = {"file": None, "verification": s["verification"], "discriminating": s["discriminating"], "quality": s["quality"], "quality_reasons": s.get("quality_reasons"), "steps": s["steps"],
         "buggy_runs_failed": s.get("buggy_runs_failed"), "fixed_runs_passed": s.get("fixed_runs_passed"), "flakiness": s.get("flakiness"), "source": _ref(r["g"] / ("pipeline_results_27d.json" if syn27 else "pipeline_results.json")),
         "validated": bool(s["discriminating"]) and s["verification"] == "SUCCESS", "source_code": None, "source_note": ""}
    if bug == "BUG-001" and CANON_TEST.is_file():
        src = CANON_TEST.read_text(encoding="utf-8")
        t.update(file=CANON_TEST.name, sha256=_sha(CANON_TEST), source_code=redact_credential_literals(src)[:MAX_SRC], source_lines=src.count("\n") + 1, placeholders=sorted(set(re.findall(r"\{\{[^}]*\}\}", src)))[:20],
                 source_note="The canonical regression test (sha256 begins f0a0cd6c, computed on the file on disk). Credential literals are redacted in this displayed copy only. The discrimination result above comes from the stored 27D pipeline run.")
    else:
        t["source_note"] = "The generated test file of this stored run was written to a temporary folder and is not kept, so its source cannot be shown. Only the stored result is available."
    return {**base, "available": True, "tests": [t], "execution": {"offered": False, "reason": "Running tests from the UI is not offered: it would start the reference app and the test runner. The stored discrimination result is shown instead."}}


def _src_file(rel: str) -> tuple[str, int] | None:
    p = (SRC_ROOT / rel).resolve()
    if SRC_ROOT.resolve() not in p.parents or not p.is_file() or "services" not in p.parts:
        return None
    lines = hide_seeded_lines(p.read_text(encoding="utf-8").splitlines())
    return "\n".join(lines)[:MAX_SRC], len(lines)


def localization_view(store: RunStore, run_id: str) -> dict:
    run = store.get(run_id)
    bug = _run_bug(run)
    base = {"run_id": run_id, "caveats": caveats("localization"), "rankings": [], "sources": {}}
    if not bug:
        return {**base, "available": False, "reason": "Fault localization was not run for this analysis."}
    r = _results(bug)
    loc = r["pr"].get("localization")
    if bug == "BUG-001" and LOC_REPORT.is_file():
        d = json.loads(LOC_REPORT.read_text(encoding="utf-8"))
        files = sorted({x["file_path"] for x in d["rankings"]})
        sources = {}
        for f in files:
            s = _src_file(f)
            if s:
                sources[f] = {"text": s[0], "lines": s[1]}
        rows = []
        for x in d["rankings"]:
            full = sources.get(x["file_path"], {}).get("text", "").split("\n")      # the whole file is the authority: a context window can start inside a hidden block
            ctx = [full[c["line_number"] - 1] if 0 < c["line_number"] <= len(full) else hide_seeded(c["content"]) for c in x["source_context"]]
            rows.append({"rank": x["rank"], "file": x["file_path"], "line": x["line_number"], "score": x["ochiai_score"], "ef": x["ef"], "ep": x["ep"], "nf": x["nf"], "np": x["np"],
                         "failing_executions": x["failing_execution_ids"], "passing_executions": x["passing_execution_ids"], "explanation": x["explanation"],
                         "context": [{"line": c["line_number"], "text": t, "target": c["is_target"]} for c, t in zip(x["source_context"], ctx)]})
        ev = d["evidence_summary"]
        ds = d["discrimination_summary"]
        return {**base, "available": True, "kind": "full", "source": _ref(LOC_REPORT), "formula": "Ochiai",
                "evidence": {"adequacy": ev["spectrum_adequacy"], "failing": ev["failing_executions_count"], "passing": ev["passing_executions_count"], "reasons": ev["quality_reasons"]},
                "discrimination": {"grade": ds["grade"], "top_tie_group_size": ds["highest_scoring_tie_group_size"], "unique_scores": ds["unique_suspiciousness_scores_count"]},
                "note": "Ranks are statement scores. Many statements share the top score (ties); the rank order inside a tie is arbitrary and is not evidence that the first statement is the defect.",
                "rankings": rows, "sources": sources, "hidden_note": "Comments and log strings that annotate the seeded benchmark bug are replaced by a placeholder in this view."}
    if not loc:
        return {**base, "available": False, "reason": "No stored localization result for this bug."}
    return {**base, "available": True, "kind": "summary", "source": _ref(r["g"] / "pipeline_results.json"),
            "summary": {"failing": loc["failing"], "passing": loc["passing"], "adequacy": loc["spectrum_adequacy"], "top1": loc["top1"], "top_tie_group": loc["top_tie_group"], "discrimination": loc.get("discrimination")},
            "note": "Only the summary of this localization was stored: the top-ranked location, its tie-group size and the spectrum adequacy. The per-line ranking and coverage were not kept, so no source view is offered."}


def repair_view(store: RunStore, run_id: str) -> dict:
    store.get(run_id)
    b = budget_mod.panel()
    try:
        fz = json.loads((ROOT / budget_mod.FREEZE).read_text(encoding="utf-8"))
        aider = {"version": fz.get("aider", {}).get("version"), "edit_format": fz.get("aider", {}).get("edit_format")}
    except Exception:
        aider = {}
    return {"run_id": run_id, "status": "deferred", "reason": "Repair execution needs a model API key and billing, neither of which is configured. No model is called and no patch exists.",
            "agent": {"status": "not configured", "provider": "none", "model": "none", "attempts": [], "aider": aider},
            "sandbox": {"validation_engine": {"mode": "Docker container (isolated)", "details": "Used by the ValidationEngine to apply a candidate patch and run the visible test, the DemoShop suite and the held-out checks. Network none, dropped capabilities and resource limits are set by the engine."},
                        "aider_runtime": {"mode": "host virtual environment, proxy-only egress", "details": "Weaker isolation than Docker. Aider is not containerized: its only network path is the local budget proxy, shell suggestions are disabled and auto-commit is off."},
                        "monitoring": {"cpu": "not collected", "memory": "not collected", "container_lifecycle": "not collected", "reason": "No sandbox run is active, and the engine does not export live resource metrics."}},
            "patch": {"available": False, "reason": "No candidate patch exists because no repair has run. A patch is never fabricated."},
            "verification_steps": ["Apply the candidate patch in an isolated workspace", "Run the original regression test", "Run the existing test suite", "Run additional checks (patch inspection, secret scan)", "Check for regressions", "Generate validation evidence"],
            "verification_note": "A repair counts as successful only after independent verification, never because a model produced code.",
            "budget": {k: b.get(k) for k in ("available", "freeze", "plan_costs", "studies", "preflight", "rehearsal", "ledger", "no_key_displayed", "model_calls_made")}}


def delivery_view(store: RunStore, run_id: str) -> dict:
    run = store.get(run_id)
    steps = []
    if CI_TEMPLATE.is_file():
        txt = CI_TEMPLATE.read_text(encoding="utf-8")
        steps = re.findall(r"^\s+- (?:name: (.+)|uses: (.+))$", txt, flags=re.M)
        steps = [a or b for a, b in steps]
    return {"run_id": run_id, "label": "DRY-RUN / MOCK", "real_pr": False,
            "explanation": "No pull request or CI run exists for this analysis. The delivery code only supports a dry run, a local bare remote and a mocked GitHub API; no real GitHub write is ever made from here.",
            "branch": {"source": run["inputs"]["repository"].get("branch", "main"), "repair": "not created (no patch)"},
            "pull_request": {"exists": False, "title_would_be": f"Fix: {run['inputs'].get('title') or run['inputs'].get('issue', '')[:60]}", "url": None, "status": "none"},
            "ci": {"template": CI_TEMPLATE.relative_to(ROOT).as_posix() if CI_TEMPLATE.is_file() else None, "steps": steps, "runs": [], "note": "The CI template is real. No run has happened, so no check results are shown."},
            "approval": {"required": True, "policy": "Human review is required. Nothing is merged or pushed to main automatically; branch protection is never bypassed."},
            "adapters": [{"name": "GitHubPRAdapter dry-run", "kind": "DRY-RUN"}, {"name": "local bare remote flow", "kind": "LOCAL REMOTE"}, {"name": "MockGitHubAPI / MockCIClient", "kind": "MOCK"}]}


def _md(report: dict) -> str:
    L = [f"# ReplaySmith analysis {report['run_id']}", "", f"*{report['mode_note']}*", ""]
    for s in report["sections"]:
        L += [f"## {s['title']}", f"_Evidence class: {s['class']}_", ""] + [f"- {x}" for x in s["lines"]] + [""]
    L += ["## Evidence references"] + [f"- `{e['path']}` ({e['sha256_short']})" for e in report["evidence"]] + [""]
    return "\n".join(L)


def report_view(store: RunStore, run_id: str, markdown: bool = False):
    run = store.get(run_id)
    st = run["stages"]
    S = lambda k: st.get(k, {"status": "not_started", "summary": {}, "note": ""})
    sums = lambda k: S(k).get("summary") or {}
    evidence: list[dict] = []
    for s in st.values():
        for a in s.get("artifacts") or []:
            if isinstance(a, dict) and a.get("path"):
                evidence.append({"path": a["path"], "sha256_short": a.get("sha256_short", "")})
    sec = []

    def add(title, klass, lines):
        sec.append({"title": title, "class": klass, "lines": lines})

    inp = run["inputs"]
    add("1. Issue description", "Observed (user input)", [inp.get("issue", "")])
    add("2. HAR ingestion", "Observed", [f"{(inp.get('har') or {}).get('filename')} ({(inp.get('har') or {}).get('size_bytes')} bytes), status {S('har_ingestion')['status']}" + (f", {sums('har_ingestion').get('entries')} entries" if sums('har_ingestion').get("entries") else "")])
    rp = sums("replay")
    add("3. Replay", "Observed (live run)" if S("replay").get("source") == "live" else "Observed (stored result)" if rp else "Deferred / not run",
        [f"Status {S('replay')['status']}"] + ([f"Assessment {rp.get('buggy_assessment') or rp.get('assessment')}, HTTP {rp.get('buggy_http_status') or rp.get('http_status')}"] if rp else [S("replay").get("note") or "No replay result."]))
    add("4. Reconstructed workflow", "Algorithm inference", [f"{sums('workflow').get('interactions', '?')} interactions, status {S('workflow')['status']}"])
    dp = sums("dependency_inference")
    computed = False
    if not dp and _run_bug(run):
        from replaysmith.workspace_api import workflow_view
        wv = workflow_view.build(store, run_id)
        if wv.get("available"):
            ec = wv["edge_counts"]
            dp = {"flow_mode": wv["flow_mode"], "edges_total": ec["credential"] + ec["data"] + ec["ambiguous"], "credential_edges": ec["credential"], "confirmed_data_edges": 0, "unconfirmed_or_ambiguous": ec["data"] + ec["ambiguous"]}
            computed = True
    add("5. Dynamic dependencies", ("Algorithm inference (computed now from the fixture HAR)" if computed else "Algorithm inference (not confirmed)") if dp else "Not available",
        [f"{dp.get('edges_total')} engine edges: {dp.get('credential_edges')} credential, {dp.get('confirmed_data_edges')} confirmed data, {dp.get('unconfirmed_or_ambiguous')} unconfirmed or ambiguous. Value-flow {dp.get('flow_mode')}."] if dp else [S("dependency_inference").get("note") or "Not available."])
    mz = sums("minimization")
    add("6. Minimization", "Experimental result (stored)" if mz else "Deferred / not run",
        [f"Reduced {mz.get('original')} to {mz.get('minimized')} steps in {mz.get('evaluations')} evaluations; 1-minimal: {mz.get('is_1_minimal')}. Algorithm: ReplayDD (default). Experimental baselines are not part of this analysis."] if mz else ["Not run for this analysis."])
    nc = sums("necessity")
    add("7. Necessity analysis", "Experimental result (stored)" if nc else "Deferred / not run",
        [f"Experiments: {nc.get('experiments')}. Labels (TRIGGER is retired): " + ", ".join(f"{k}={LABELS.get(v, 'Unclear')}" for k, v in (nc.get('roles') or {}).items())] if nc else ["Not run for this analysis."])
    sy = sums("synthesis")
    add("8. Regression test", "Experimental result (stored)" if sy else "Deferred / not run",
        [f"Verification {sy.get('verification')}, discriminating buggy from fixed: {sy.get('discriminating')}, quality {sy.get('quality')}. Generation is not validation: see the Regression Tests screen."] if sy else ["Not run for this analysis."])
    lc = sums("localization")
    if not lc and _run_bug(run) == "BUG-001" and LOC_REPORT.is_file():
        d = json.loads(LOC_REPORT.read_text(encoding="utf-8"))
        t = d["rankings"][0]
        lc = {"top1": f"{t['file_path']}:{t['line_number']}", "top_tie_group": d["discrimination_summary"]["highest_scoring_tie_group_size"]}
        evidence.append(_ref(LOC_REPORT))
    add("9. Fault localization", "Algorithm inference (stored)" if lc else "Deferred / not run",
        [f"Top-ranked location {lc.get('top1')}; top tie group {lc.get('top_tie_group')} statements share the highest score. A top rank within a tie is not evidence of the defect."] if lc else ["Not run for this analysis."])
    add("10. Repair", "Deferred", ["No model is configured; no repair has run and no patch exists."])
    add("11. Sandbox verification", "Deferred", ["Nothing to verify: there is no candidate patch."])
    add("12. GitHub PR and CI", "Deferred (dry-run / mock only)", ["No pull request or CI run exists. Delivery code supports only a dry run, a local remote and mocks."])
    cav = [f"{c['claim']} ({c['status']}): {c['wording']}" for c in research.claims().get("claims", [])][:8]
    add("13. Limitations", "Research caveats (from paper/CLAIMS_TO_EVIDENCE.md)", cav + ["Single synthetic reference application family; small N; ReplayDD v2 is not adopted; cdd_lite is experimental; TRIGGER is retired."])
    seen, ev = set(), []
    for e in evidence:
        if e["path"] not in seen:
            seen.add(e["path"]); ev.append(e)
    add("14. Evidence references", "Index", [f"{e['path']} ({e['sha256_short']})" for e in ev] or ["No stored artifact is attached to this analysis."])
    report = {"run_id": run_id, "mode_note": "Live analysis: only the stages that ran are filled in." if run["mode"] == "live" else "Stored analysis: results come from stored benchmark artifacts, not from a run just now.",
              "classes": ["Observed", "Algorithm inference", "Experimental result", "Unverified hypothesis", "Deferred"], "sections": sec, "evidence": ev}
    if markdown:
        return _md(report)
    return report
