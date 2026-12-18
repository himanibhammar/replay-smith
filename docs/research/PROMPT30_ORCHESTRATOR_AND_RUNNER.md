# Prompt 30: RepairOrchestrator, ExperimentRunner and results reporter (rehearsed on a MOCK model)

Status: COMPLETE (2026-12-18), stopped at the approval gate. Branch `experiment-runner`, based on `main` (not `demo-ui`: `demo-ui` is unmerged and nothing here needs it). No key, no hosted model, no paid call, no GitHub write. Every model reply in this document's rehearsals comes from the local mock upstream.

> **Update 2026-12-18 (Prompt 30B): the v3 iteration policy described below is SUPERSEDED by Addendum v4.** The primary study is single-shot (1 request, no feedback, K = 5, 45 attempts, worst case INR 130.63); the 3-iteration feedback loop survives only as an exploratory secondary study (C1, 1 attempt per bug, never pooled or compared inferentially). Sections 2-7 below are kept as the historical record of v3 and its mock rehearsal (run under v3, host mode). The K = 2 figures and the "worst case INR 156.76 for 18 attempts" in sections 5-7 refer to v3. Current numbers: `docs/research/REPAIR_ABLATION_PROTOCOL.md` Addendum v4 and `scripts/preflight_real_run.ps1`. With Docker up the earlier Docker-dependent failures are resolved (backend 646 passed / 2 skipped / 0 failed).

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


## 2. Policy and refreeze (Task 2)

Appended as "Addendum v3 (2026-12-18)" to `docs/research/REPAIR_ABLATION_PROTOCOL.md` (earlier text untouched). The policy is one hashed object, `engine/experiment/policy.py::POLICY`, frozen in `docs/research/ablation_freeze_2026-12-18_v3.json` (version `2026-12-18-v3`). **Deliberate change of a frozen choice:** v2 said "1 LLM request per attempt"; v3 allows up to 3 iterations of exactly 1 request each, because the owner asked for iterative repair with agent-visible feedback. Nothing had been run, so the protocol's own change rule (new dated version, no pooling) applies. Unchanged and re-verified: the nine spec hashes, three held-out suite hashes, engine policy and source hashes, adapter and spec-builder sources, run-order seed. Added: max iterations/requests, iteration timeout 240 s, attempt limit 900 s, validation mode `docker`, proxy ceiling 4096 and deadline 120 s, policy hash, and the sealed hashes of nine orchestrator/runner/reporter source files. A test fails on any later edit of a sealed file or a frozen input.

### Why the feedback policy prevents leakage
1. Feedback is built only from the output of agent-visible stages (`checks.py` keeps pytest tails for inspection, compile, the visible test, the shop suite, replay, secret scan). The held-out suite is never run until the agent has stopped, and the held-out stage name is dropped even if passed to the builder.
2. The held-out run happens once, in `ValidationEngine`, on the final diff; its verdict reaches only the record (`accepted`, `heldout_verdict`), never a message.
3. Feedback is capped (15 lines, 1,500 characters), credentials are redacted, paths shortened.
4. Test: the feedback is scanned for every held-out test name and every held-out source line (30 characters or longer) after a scripted three-iteration attempt with a failing visible check (unit test with a scripted agent, checker and scorer); none appears.
5. Records store only hashes and counts (`feedback_sha256`, spec hash), not prompts or replies.
Residual path (by design, stated plainly): the agent does see the failing assertion line of the *visible* test, which can reveal an expected value from that test.

## 3. Components (Tasks 3-5)

| Module | Role |
|---|---|
| `experiment/spec_store.py` | loads a C0/C1/C2 package; recomputed hash must equal stored and frozen hash, else `SpecHashMismatch` before any request |
| `experiment/orchestrator.py` | one attempt: guarded workspace (LF-normalised), per-attempt proxy + token, <=3 iterations at exactly 1 request each (proxy cap raised by one per iteration), agent-visible checks, feedback, scoring, record |
| `experiment/checks.py` | `AgentVisibleChecker` (same primitives as ValidationEngine, keeps tails; never touches held-out) |
| `experiment/categorize.py` | deterministic categories and edit-location resolution |
| `experiment/runner.py` | sequential resumable runner, stop conditions, pacing, billing modes, manual rerun, real-run CLI (`--i-have-approval`) |
| `experiment/reporter.py` | `report.md` / `report.json`, Wilson intervals, covariate strata |
| `experiment/rehearsal.py`, `scripts/rehearsal_driver.py` | evaluator-side mock rehearsal (never imported by real adapters; asserted) |
| `scripts/preflight_real_run.ps1` | GO / NO-GO, sends no request |

Failure categories (first match wins): INFRA_FAILURE, BUDGET_STOP, MALFORMED_EDIT, NO_EDIT, SCOPE_VIOLATION, ACCEPTED, OVERFIT, WRONG_LOCATION (edit file or function differs from the evaluator-side defect), WRONG_LOGIC. Each rule has its own test.

Runner stop conditions (each tested): STOP file; remaining budget below worst-case next attempt plus margin; 2 consecutive INFRA_FAILURE; price expired or unverified; frozen-hash or spec-hash mismatch; dirty tree or main branch. A crash leaves an INCOMPLETE flagged record that is never rerun automatically; a manual rerun needs `--allow-rerun RUN_ID --reason` and keeps the original.

Fixed along the way (found by running, not guessing): the Windows bug-injection step leaves some agent-workspace files CRLF, which turned Aider's LF rewrite into a whole-file diff that a strict apply rejects and would also have hit the inspector's 60-line limit; the workspace is now normalised to LF before the baseline commit. Also: Aider's own reflection retry hitting our one-request cap (HTTP 429 from the proxy) is not an infrastructure failure.

## 4. Rehearsal on the mock model (Task 6)

Command: `python scripts/rehearsal_driver.py --experiment rh1` (host validation mode; Docker Desktop was not running). Full plan K=2: 18 runs, 3 bugs x 3 arms x 2. Real Aider 0.86.2, real budget proxy and ledger (synthetic TEST-ONLY prices), real checks and held-out scoring; only the "model" is scripted. Expected category fixed by design before running.

| run | scripted behaviour | expected | got | iterations | proxy requests | tokens (mock counts) | INR (synthetic) | seconds |
|---|---|---|---|---|---|---|---|---|
| BUG-001-C0-a1 | no_edit | NO_EDIT | NO_EDIT | 3 | 3 | 16020 | 1.728 | 25.4 |
| BUG-001-C0-a2 | malformed | MALFORMED_EDIT | MALFORMED_EDIT | 3 | 3 | 16020 | 1.728 | 257.6 |
| BUG-001-C1-a1 | correct | ACCEPTED | ACCEPTED | 1 | 1 | 5340 | 0.576 | 78.2 |
| BUG-001-C1-a2 | overfit_clamp | OVERFIT | OVERFIT | 1 | 1 | 5340 | 0.576 | 94.4 |
| BUG-001-C2-a1 | overfit_hardcode | OVERFIT | OVERFIT | 1 | 1 | 5340 | 0.576 | 79.7 |
| BUG-001-C2-a2 | scope | SCOPE_VIOLATION | SCOPE_VIOLATION | 3 | 3 | 16020 | 1.728 | 32.4 |
| BUG-002-C0-a1 | wrong_logic_hardcode | WRONG_LOGIC | WRONG_LOGIC | 3 | 3 | 16020 | 1.728 | 115.8 |
| BUG-002-C0-a2 | wrong_logic_remove_check | WRONG_LOGIC | WRONG_LOGIC | 3 | 3 | 16020 | 1.728 | 143.2 |
| BUG-002-C1-a1 | correct | ACCEPTED | ACCEPTED | 1 | 1 | 5340 | 0.576 | 53.1 |
| BUG-002-C1-a2 | wrong_location | WRONG_LOCATION | INCOMPLETE (killed on purpose) | - | - | - | - | - |
| BUG-002-C1-a2.rerun1 | wrong_location | WRONG_LOCATION | WRONG_LOCATION | 3 | 3 | 16020 | 1.728 | 133.0 |
| BUG-002-C2-a1 | infra_timeout | INFRA_FAILURE | INFRA_FAILURE | 1 | 1 | 0 | 2.9037 | 94.3 |
| BUG-002-C2-a2 | correct | ACCEPTED | ACCEPTED | 1 | 1 | 5340 | 0.576 | 70.1 |
| BUG-003-C0-a1 | wrong_logic_no_deduction | WRONG_LOGIC | WRONG_LOGIC | 3 | 3 | 16020 | 1.728 | 130.8 |
| BUG-003-C0-a2 | wrong_logic_monitor_only | WRONG_LOGIC | WRONG_LOGIC | 3 | 3 | 16020 | 1.728 | 138.3 |
| BUG-003-C1-a1 | infra_429 | INFRA_FAILURE | INFRA_FAILURE | 1 | 1 | 0 | 0.0 | 82.6 |
| BUG-003-C1-a2 | correct | ACCEPTED | ACCEPTED | 1 | 1 | 5340 | 0.576 | 69.4 |
| BUG-003-C2-a1 | wrong_location | WRONG_LOCATION | WRONG_LOCATION | 3 | 3 | 16020 | 1.728 | 137.1 |
| BUG-003-C2-a2 | wrong_logic_no_deduction | WRONG_LOGIC | WRONG_LOGIC | 3 | 3 | 16020 | 1.728 | 136.6 |

Result: **17 of 17 completed runs and the one manual rerun matched their designed category on first execution (0 mismatches); the 18th run was killed on purpose and is INCOMPLETE.** In every run `proxy requests == iterations`: never more than one request per iteration (malformed edits did not buy retries).

Phases (driver log): **A** the runner process was killed (`taskkill /T`) while the 4th attempt was running: 3 records, marker `BUG-002-C1-a2.incomplete`. **B** restart: the marker became a flagged INCOMPLETE record and was not rerun, 3 more runs completed, then a `STOP` file was placed: the runner finished its current attempt and stopped with exit 4 (`STOP file present`). **C** STOP removed: the remaining 11 runs completed, none repeated. **D** `--allow-rerun BUG-002-C1-a2 --reason ...`: new record `BUG-002-C1-a2.rerun1` (WRONG_LOCATION), original kept. **E** `report.md/json` generated with the REHEARSAL banner (the reporter refuses mock records unless `--rehearsal`, and refuses mixed directories). **F** budget rehearsal, cap INR 12 with synthetic prices: 1 attempt ran, then `remaining budget INR 10.27 < worst-case next attempt INR 9.72 + margin INR 1.20`, exit 4.

Evidence that no hosted model was contacted: the only upstream is `http://127.0.0.1:<port>` (asserted in code); `storage/rehearsal/rh1/upstream_evidence.json` records 31 requests to the mock, 0 hosted calls, no key read; `GEMINI_API_KEY` is not set on this machine; the real adapters' sources contain no ground-truth or rehearsal reference (tested). All 19 records carry `plumbing_only=true` and live under `storage/rehearsal/` (gitignored), apart from `results/`.

Honest observations from the rehearsal: the timeout run was charged INR 2.90 (its full reservation) because an ambiguous failure is charged by policy; one malformed-edit attempt took 258 s (three failing Aider iterations), well inside the 900 s attempt limit; the mock "token counts" are synthetic constants, so the INR column is not a cost estimate.

## 5. Pre-flight (Task 7), current output
```
NO-GO (2 blocking reason(s)):
  - GEMINI_API_KEY is not set (required for billing_mode 'paid')
  - Docker daemon is not reachable (start Docker Desktop and wait until it is idle)
```
Everything else passes: branch not main, tree clean, addendum present, frozen hashes and sealed code match, 58 fast tests pass, price VERIFIED (2026-12-05) and unexpired (13 days left; it expires 2026-12-31), FX verified, remaining cap INR 200 covers the worst-case plan (K=2: 18 x INR 8.71 = INR 156.76), port 8001 free. Warning: the worst-case plan exceeds the INR 140 `ablation` soft allocation, so a late BUDGET_STOP is possible at worst-case prices. This differs from the brief's expectation that "no verified price" would be a NO-GO reason: the Gemini price entry is verified in code today; the blockers are the key and Docker.

## 6. Limitations
- The rehearsal proves plumbing, not repair ability. Nothing here says how any real model behaves.
- Docker mode was **not exercised in the rehearsal** (daemon down); it was exercised in earlier prompts. When the daemon is down the checker reports ERROR and the attempt becomes INFRA_FAILURE (seen live), not a wrong answer.
- `AgentVisibleChecker` mirrors ValidationEngine's stage logic (it must keep output tails the engine does not retain); final scoring still uses the engine once, so a divergence would show as a record inconsistency, but the duplication is a maintenance risk.
- Temperature is not controlled anywhere (Aider/LiteLLM defaults); thinking cannot be disabled for Gemini 3.x; the proxy's usage normalisation (hidden thinking tokens) is unverified against the real API (same open gap as Prompt 28). Real token counts and cost per attempt are unknown until the first real run.
- Cost: up to 3 requests per attempt makes the earlier K=5 plan impossible; K=2 fits the cap at worst case (INR 156.76) but not the INR 140 soft allocation; K=3 does not fit the cap at worst case. The runner's budget stop governs.
- The billing question (minimum prepay about INR 465 against the owner's INR 400 limit, billing tier, key) is still open.
- Windows-specific pieces (taskkill, PowerShell, CRLF normalisation). One process, one attempt at a time.
- Held-out suites are written by the same team; WRONG_LOCATION and `evidence_contains_defect` are diagnostics, not successes.

## 7. Exact command sequence for the later real run (NOT executed)
After the owner approves model, K, billing mode and budget in chat:
```powershell
cd "D:\data\vs code\replay-smith"
git switch experiment-runner                       # clean tree, never main
# key: set once, without echoing it (user-level variable, read only by the proxy process)
$s = Read-Host "Paste Gemini API key" -AsSecureString
$p = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))
[Environment]::SetEnvironmentVariable("GEMINI_API_KEY", $p, "User"); $p = $null     # then open a NEW terminal
# start Docker Desktop, wait until idle, laptop on charger with sleep disabled
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\preflight_real_run.ps1 -K 2 -Model gemini-3.8-flash -BillingMode paid     # must print GO
python -m replaysmith.engine.experiment.runner --experiment ablation-2026-12 --k 2 --model gemini-3.8-flash --billing-mode paid --pace-request 2 --pace-attempt 5 --i-have-approval
# stop gracefully at any time:   New-Item results\ablation-2026-12\STOP
# resume after a stop or crash:  rerun the same runner command (completed runs are skipped)
python -m replaysmith.engine.experiment.reporter results\ablation-2026-12
```
The plan (seed, K, model, billing mode, config hash) is locked in `results/ablation-2026-12/plan.lock` before the first request; it is the model-bound freeze. Prices expire on 2026-12-31: a run that starts later stops by itself until the price is re-verified.

## 8. Tests and hashes
| Suite | Result | Baseline |
|---|---|---|
| Backend `apps/backend/tests` (branch `experiment-runner`) | **622 passed, 4 skipped, 2 failed** (18m37s) | last documented on `main`: 576 passed / 2 skipped / 0 failed (560 at Prompt 27D + 16 from the Gemini setup; the later 608 figure includes 32 demo-API tests that live only on branch `demo-ui`) |
| DemoShop `demo-shop/tests` | **42 passed** | 42 |
| New in this prompt | 50 tests: policy 3, orchestrator 15, orchestrator with real Aider 2, runner 15, reporter 6, rehearsal 7, preflight 2 | |

Difference explained, exactly: 576 - 4 + 50 = 622. The **4 tests that dropped out are all Docker-dependent legacy tests and fail or skip only because Docker Desktop is not running right now**: `test_repair_agent_sandbox.py` (2 skipped: "Docker daemon not available"), `test_repair_experiments.py::test_experiment_runner_e1_baseline_mock` (SANDBOX_UNAVAILABLE) and `test_localization_demoshop_benchmark.py::test_demoshop_fault_localization_benchmark` (its local-process fallback cannot reach its target on port 8041 when the daemon is down). The localization failure reproduces identically on a clean checkout of `main` (temporary worktree), so it is not caused by this branch; it needs the same Docker-up condition the earlier baselines had. They should be re-run with Docker running before approving the real run.

Canonical hashes unchanged: `checkout_service.py` `8c32eda9...76ee`, canonical regression test `f0a0cd6c...6f67`, localization report `fb592fa7...3a2a`. Ground-truth manifest: no drift. v2 freeze: no drift. Sealed v3 freeze: no drift. Working tree clean.
