"""Generate paper/CLAIMS_TO_EVIDENCE.md: every claim the paper might make -> the exact artifact (path + SHA-256 computed now), a status and the strongest honest wording.

Statuses: SUPPORTED / PARTIAL / PENDING-KEY (needs the model run) / PENDING-GITHUB / UNSUPPORTED. The text of each claim is written by hand below; hashes are computed
from the files on disk, so re-running after a result changes keeps the document consistent. A missing artifact is reported as MISSING, never silently skipped.
"""
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CLAIMS = [
    ("C1", "ReplaySmith reproduces seeded failures deterministically from a recorded workflow.", "SUPPORTED (own bugs only)",
     ["storage/benchmarks/ground_truth/BUG-002/pipeline_results_27d.json", "storage/benchmarks/ground_truth/BUG-003/pipeline_results_27d.json", "storage/research/taskboard/pipeline_summary.json"],
     "On 3 DemoShop bugs and 30 TaskBoard workloads the failure fingerprint reproduced in every replay (30/30 TaskBoard). The detector only recognises HTTP status >= 400, so silent wrong-value bugs are not detected unless they surface as an error."),
    ("C2", "ReplayDD shrinks failing workflows substantially.", "SUPPORTED",
     ["storage/research/minimization_comparison/summary.json", "storage/research/taskboard/pipeline_summary.json"],
     "Median final length 10 from 15-60 steps on DemoShop workloads; 15.3 -> 7.0 (TB-001), 16.4 -> 8.3 (TB-002), 15.0 -> 6.0 (TB-003) on TaskBoard."),
    ("C3", "ReplayDD needs fewer oracle evaluations than generic delta debugging.", "NOT SUPPORTED (v1); v2 fewer evaluations but fails the adoption rule",
     ["storage/research/minimization_comparison/summary.json", "storage/research/minimization_comparison/analysis.md", "storage/research/flow_comparison_dev/summary.json", "storage/research/final_evaluation/minimization/summary.json"],
     "NOT SUPPORTED for the original ReplayDD (v1): versus ddmin the development median difference is -3 evaluations (p = 0.58); ProbDD and cdd_lite need fewer. With the structural id-flow graph (v2) ReplayDD needs far fewer evaluations than every baseline, including on the frozen final set (N = 8 per id regime, p = 0.008 vs v1 and vs ddmin), but the pre-registered adoption rule fails because its results are larger and less often 1-minimal; and cdd_lite with the same graph is better still. Do not claim a ReplayDD search advantage."),
    ("C4", "ReplayDD avoids dependency-violating candidates that a generic search executes.", "SUPPORTED (graph-driven; not specific to ReplayDD)",
     ["storage/research/minimization_comparison/summary.json", "storage/research/final_evaluation/minimization/summary.json"],
     "Development, v1 vs ddmin: lower in 20 of 21 workflows (median -32, p = 0.0005). With sequential ids the v1 graph recovers 0 of 192 true flows; v2 recovers 184/192 (dev) and 68/68 (final). On the final set ReplayDD v2 and cdd_lite v2 execute 0 dependency-violating candidates in both regimes, ddmin 60-66. The reduction comes from the graph; cdd_lite, a simple dependency-aware baseline, achieves it too."),
    ("C5", "ReplayDD produces smaller final workflows than baselines.", "UNSUPPORTED",
     ["storage/research/minimization_comparison/summary.json", "storage/research/minimization_comparison/trace_analysis.json"],
     "Reversed, and replicated on the frozen final set: ReplayDD v2 leaves a median 15.5 (sequential) / 14 (opaque) steps against 6 / 7 for ddmin and 4 / 5 for cdd_lite v2 (N = 8 per regime; larger in 8/8 workloads vs cdd_lite v2). Post-hoc: its dependency partitioning splits leaves from non-leaves rather than using connected components, so net-zero pairs are not removed as units (not tested by an experiment)."),
    ("C6", "The Necessity Map identifies the trigger interaction.", "NOT SUPPORTED (claim retired); ESSENTIAL-vs-NOISE PARTIAL",
     ["storage/research/taskboard/pipeline_summary.json", "docs/research/HTTP_CLASS_DIAGNOSIS.md", "docs/research/NECESSITY_TRIGGER_DECISION.md", "storage/research/necessity_trigger_dev.json"],
     "Retired. TRIGGER is unreachable by construction (it needs caller-supplied input mutations the pipeline never passes) and was never emitted on 3 DemoShop bugs, 30 development or 24 final TaskBoard workloads. Claim only that the Necessity Map separates essential from noise interactions (essential recall 0.99-1.00, precision 0.77-1.00 on development TaskBoard), see NECESSITY_TRIGGER_DECISION.md."),
    ("C7", "Synthesized visible regression tests discriminate buggy from fixed code.", "PARTIAL",
     ["docs/research/evidence_validity_v2.json", "storage/research/taskboard/pipeline_summary.json", "storage/research/final_evaluation/final_tables.json", "storage/research/null_safe_dev/taskboard.jsonl"],
     "With the opt-in null-safe synthesis, TB-001/002/003 discriminate in 10/10 sequential-id workloads each on the frozen final set (0/10 without it); DemoShop BUG-001 5/10 (0/10 without). Not for opaque ids (0/10 everywhere: the unmodified pipeline cannot rebind them) and not with the v2 value graph (unresolved placeholders). The BUG-001 canonical test is circular by construction: it encodes the failure it was synthesized from and cannot show that a patch is right. Null-safe is off by default and not part of the frozen v4 evidence."),
    ("C8", "Spectrum-based localization isolates the defect.", "UNSUPPORTED (as a general claim)",
     ["docs/research/evidence_validity_v2.json", "storage/research/taskboard/pipeline_summary.json", "storage/research/http_class_improvement/loc_rows.json"],
     "Honest wording: the defect is in the top tie group for BUG-001 (tie of 15 lines) and not in it for BUG-002, BUG-003 or any TaskBoard bug. Ties are reported as intervals, not as a rank."),
    ("C9", "The C1 evidence package contains the defect location.", "PARTIAL",
     ["docs/research/evidence_validity_v2.json", "storage/research/taskboard/pipeline_summary.json", "docs/research/EVIDENCE_QUALITY_SIX_BUGS.md", "storage/research/final_evaluation/final_tables.json"],
     "evidence_contains_defect is true for C1 on BUG-001 and BUG-002, false on BUG-003, and 0/30 (development) and 0/24 (final, both flag sets) on TaskBoard, even where C1 names the right file. This is why the protocol records the covariate and has the C2 (oracle-localized) arm; the pooled C1 effect will mostly measure localization quality."),
    ("C10", "Independent held-out validation catches wrong patches that pass everything an agent can see.", "SUPPORTED (same-team tests)",
     ["storage/benchmarks/ground_truth/engine_results.json", "docs/research/PROMPT27B_INDEPENDENT_VALIDATION.md", "docs/research/taskboard_ground_truth_manifest.json"],
     "DemoShop: 3 correct fixes are accepted and all 8 wrong patches are rejected by the held-out suite; only 3 of the 8 (BUG-001 wrong_a, wrong_b, wrong_d) pass the visible test AND the existing DemoShop suite, so only those 3 are caught by held-out tests alone (the other 5 also fail the DemoShop suite). TaskBoard: all 7 wrong patches pass the visible test and the app suite and fail the held-out suite. The held-out tests were written by the authors; a wrong patch was once missed and the BUG-003 suite was extended afterwards (documented)."),
    ("C11", "The budget proxy enforces the spending cap before any upstream call.", "SUPPORTED (mock upstream); PENDING-KEY (real provider)",
     ["docs/research/PROMPT27A_BUDGET_PROXY_AND_AIDER.md", "docs/research/PROMPT30_ORCHESTRATOR_AND_RUNNER.md"],
     "Tests and rehearsals show refusals before the upstream, no retries, circuit breaker, unverified-price refusal. No real provider call has ever been made; the real adapter is untested against the live API."),
    ("C12", "The repair agent runs in an isolated sandbox.", "PARTIAL",
     ["docs/research/PROMPT27A_AIDER_COMPATIBILITY.md"],
     "Aider runs in a host virtual environment with only the proxy as egress; validation can run in Docker. Host-venv isolation is weaker than a container and must be described as such."),
    ("C13", "Supplying ReplaySmith evidence (C1) improves LLM repair over a plain ticket (C0).", "PENDING-KEY",
     ["docs/research/REPAIR_ABLATION_PROTOCOL.md", "docs/research/ablation_freeze_2026-12-18_v4.json"],
     "No model repair has been run. The pre-registered primary study (C0/C1/C2, K = 5, single shot) is frozen by hash. Do not state any effect."),
    ("C14", "C2 (oracle-localized) separates repair ability from localization quality.", "PENDING-KEY; diagnostic only",
     ["docs/research/REPAIR_ABLATION_PROTOCOL.md"],
     "C2 is not a deployable condition. It exists to measure the repair stage when the location is right."),
    ("C15", "The HTTP-class improvements (control-dependence localization, neighbour mutations) help.", "see summary",
     ["storage/research/http_class_improvement/summary.json", "storage/research/http_class_improvement/summary.md", "docs/research/PREREG_http_class_improvement.md"],
     "Report exactly the pre-registered old-vs-new table, including regressions; no p-values (N = 1 per DemoShop bug)."),
    ("C16", "Opening a real pull request and reading CI works end to end.", "PENDING-GITHUB",
     ["docs/GITHUB_REAL_RUN_GUIDE.md", "scripts/real_pr_demo.ps1"],
     "Verified only against a local bare remote and a mocked API. The CI workflow has never run on GitHub."),
    ("C18", "A structural id-flow graph recovers the true id dependencies that value equality misses.", "SUPPORTED (generator-declared flows, same-team)",
     ["storage/research/flow_v2_dev/flow_scores.json", "storage/research/flow_comparison_dev/flow_scores.jsonl", "storage/research/final_evaluation/final_tables.json", "storage/research/final_evaluation/minimization/summary.json"],
     "Final set, sequential ids: v1 recall 0/68 (DemoShop) and 0/127 (TaskBoard), v2 68/68 and 127/127; opaque ids: v1 51/64 and 106/137, v2 64/64 and 137/137; precision 0.96-1.00 (a lower bound). The flows are those the generators declare; the rule was designed after seeing development traces."),
    ("C19", "A minimizer using the structural graph needs fewer evaluations and produces no dependency-violating candidates.", "SUPPORTED for cdd_lite v2; NOT SUPPORTED for ReplayDD v2",
     ["storage/research/flow_comparison_dev/summary.json", "storage/research/final_evaluation/minimization/summary.json", "docs/research/FLOW_V2_DEV_RESULTS.md", "docs/research/FINAL_EVALUATION.md"],
     "cdd_lite v2 vs v1, final set: evaluations 40 vs 85 (sequential) and 49 vs 62 (opaque), 0 dependency-violating, 1-minimal 8/8, N = 8 per regime. ReplayDD v2 fewer evaluations but larger and less often 1-minimal results; the adoption rule fails in both regimes."),
    ("C17", "The approach generalises beyond one application.", "PARTIAL",
     ["docs/research/TASKBOARD_GENERALIZATION.md", "storage/research/taskboard/pipeline_summary.json"],
     "Two small applications written by the same team, 6 bugs. Replay and ReplayDD transfer; the Necessity Map and localization did not."),
]

WEAK_POINTS = [
    "The visible regression test is circular for BUG-001: it encodes the failure it was synthesized from, so it cannot show that a patch is right (C7, C10).",
    "All original results come from one application (DemoShop); the second application (TaskBoard) was written by the same team and was not independent.",
    "Aider runs in a host virtual environment (weaker isolation than Docker); egress control is proxy-based, not kernel-level.",
    "Localization produces large tie groups; every rank must be reported as an interval.",
    "C2 is a diagnostic arm, not a deployable condition.",
    "The Necessity Map found no trigger on any bug; the paper must not claim trigger identification.",
    "ReplayDD's measured advantage is avoided invalid candidates (given a good value graph), not final size or 1-minimality; ReplayDD v2 was not adopted and cdd_lite (our own re-implementation) beats it.",
    "The frozen final set has 8 DemoShop workloads per regime for minimization and one DemoShop bug; the synthesizer cannot use the v2 graph or opaque ids; C1 contained the defect in 0/24 final TaskBoard workloads.",
    "Hand-written ticket titles, hand-written localization scenarios and same-team held-out tests are researcher degrees of freedom.",
    "No model repair, no real GitHub PR and no real CI run exist yet.",
]


def sha(rel: str) -> str:
    p = ROOT / rel
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "MISSING"


def main() -> None:
    out = ["# Claims to evidence", "",
           "Generated by `scripts/build_claims_to_evidence.py`; hashes are computed from the files at generation time. A claim is only as strong as its status.", "",
           "| id | claim | status | artifact (SHA-256, first 16) | strongest honest wording |", "|---|---|---|---|---|"]
    for cid, claim, status, arts, wording in CLAIMS:
        a = "<br>".join(f"`{x}` ({sha(x)[:16]})" for x in arts)
        out.append(f"| {cid} | {claim} | **{status}** | {a} | {wording} |")
    out += ["", "## Known weak points that must be stated, not hidden", ""] + [f"- {w}" for w in WEAK_POINTS]
    (ROOT / "paper/CLAIMS_TO_EVIDENCE.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    missing = [x for c in CLAIMS for x in c[3] if sha(x) == "MISSING"]
    print("written paper/CLAIMS_TO_EVIDENCE.md; missing artifacts:", missing)


if __name__ == "__main__":
    main()
