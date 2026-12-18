# Prompt 30: RepairOrchestrator, ExperimentRunner and results reporter (rehearsed on a MOCK model)

Status: IN PROGRESS. Branch `experiment-runner`, based on `main` (not `demo-ui`: `demo-ui` is unmerged and nothing here needs it). No key, no hosted model, no paid call, no GitHub write. Every model reply in this document's rehearsals comes from the local mock upstream.

## 1. Inventory (Task 1)

### 1.1 What exists and is reused unchanged
| Need | Existing module | Notes |
|---|---|---|
| Agent task packages C0/C1/C2 | `repair/spec_builder.py`, `repair/ablation_specs.py::build_all_27d`; stored at `storage/benchmarks/ablation_specs_27d/<bug>/<arm>.json` | content hash = sha256 of canonical JSON of condition + text + sorted files |
| Frozen inputs | `repair/ablation_freeze.py` (`compute_freeze`, `verify_freeze`, `run_order`, `planned_runs`), `docs/research/ablation_freeze_2026-12-05.json` | engine/adapter/spec-builder source hashes are frozen: those files must not change |
| Agent workspace + guard | `validation/workspace.py::build_agent_workspace`, `ground_truth.assert_agent_workspace_clean` | |
| Agent runner | `repair/aider/adapter.py::AiderAdapter` (clones the repo's committed HEAD per call, returns the diff), `hardened_proxy_config`, `EgressSink` | one Aider call = one clone; iteration 2 therefore needs iteration 1 committed |
| Budget | `budget/ledger.py`, `manager.py`, `proxy.py` (mutable `cfg.max_requests`, `app.state.request_count`, circuit breaker), `upstreams.py` (`GeminiUpstream`), `config.py` (`gemini_budget_config`, price `valid_until`) | |
| Scoring | `validation/engine.py::ValidationEngine` (7 stages, host/Docker), `patch_inspector.py`, `evidence_validity.py` (`defect_truth`, `enclosing_function`) | |
| Mock model | `budget/mock_upstream.py::MockUpstream` (scripted `content`/`status`/`delay`/`usage`) | |

### 1.2 Existing code that is NOT reused
`repair/experiments/{runner,metrics,models}.py` is the older E1-E4 *diagnostic* experiment framework (1,488-line runner). It has **hard-coded Gemini 2.5 Flash prices** (`metrics.py`: `$0.075 / 1M prompt, $0.30 / 1M completion`), an unrelated metric set, and no proxy/budget enforcement. Reusing it would bypass the verified-price machinery, so the new work lives in a new package `engine/experiment/`. The stale prices in `metrics.py` are flagged here and left untouched (historical).

### 1.3 What the protocol fixes
Arms C0/C1/C2 (v2 addendum); bugs BUG-001/002/003; planned runs N = 3 x 3 x K; run order `random.Random(270512).shuffle` over `sorted(bug) x arm x attempt`; Aider 0.86.2, edit format `diff`, map tokens 0; hash freeze of spec packages, held-out suites, engine policy and sources, adapter and spec-builder sources; covariate `evidence_contains_defect`; primary outcome "Correct" and secondary metrics; infra failures excluded from the reasoning denominator; stopping rules (leak-scanner hit, non-proxy egress, ledger overrun, guard violation; stop after K; stop a cell if more than 25 % infra).

### 1.4 What the protocol leaves undefined, or defines in a way that conflicts with this task (each would change results)
1. **Iterations (CONFLICT).** The v2 freeze says "Max iterations: 1 LLM request per attempt (no reflection retry)". The task requires up to 3 iterations with feedback. This changes both the construct (single-shot vs. agentic repair) and cost (up to 3x). It needs an explicit dated addendum; it is a deliberate change of a frozen choice, allowed only because no run has been made (protocol section 10).
2. **Feedback content.** Not defined. Anything fed back from held-out tests would leak; the policy must say exactly what is fed back.
3. **Definition of "Correct"/accepted.** Protocol section 6 lists the pieces; the engine's `accepted` is one concrete rule (inspector + compile + visible + shop suite + replay + held-out + secret scan). The two must be declared identical.
4. **Failure taxonomy.** Protocol uses `no_patch / patch_rejected_by_inspector / regression / heldout_fail / replay_still_fails`; this task defines NO_EDIT, MALFORMED_EDIT, SCOPE_VIOLATION, WRONG_LOCATION, WRONG_LOGIC, OVERFIT, INFRA_FAILURE, BUDGET_STOP, ACCEPTED. A mapping and precedence order are needed.
5. **Infra retry.** Protocol section 6: "retried at most once". This task: no automatic rerun at all, manual rerun only with a recorded reason. The stricter rule must be stated.
6. **Stopping rules.** Protocol: >25 % infra in a cell. Runner stop conditions here (2 consecutive INFRA, budget, STOP file, price expiry, hash mismatch, dirty tree/main) are additional and not in the protocol.
7. **K, model id, temperature, billing mode, per-attempt wall-clock limit, pacing.** Undefined by design (need approval); pacing and limits change infra-failure rates.
8. **Validation mode (host vs Docker)** for agent-visible checks and scoring. Undefined; agent-produced code executes tests, so Docker is the safer frozen choice.
9. **Order wording.** Section 4 says "interleaved C0/C1 per bug with a seed-fixed shuffle"; the freeze says one global shuffle of `sorted(bug) x arm x attempt`. The freeze (implemented, tested) is authoritative.
10. **Budget envelope.** The cost analysis (K = 5, INR 107 worst case) assumed 1 request per attempt. With 3 iterations the worst case per attempt is about 3x, so the recommended K no longer fits INR 140 (addendum re-states this).
11. **Where `evidence_contains_defect` for C0** (no location named) is recorded: false by definition, evaluator-side only.
12. **Which price/ledger.** The research ledger must be the project ledger (`storage/budget/ledger`) so the INR 200 cap is cumulative; the budget config has no `ablation` purpose tag yet.
