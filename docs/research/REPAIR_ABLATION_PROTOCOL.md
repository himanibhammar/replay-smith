# Repair Ablation Protocol (pre-registration)

Status: PRE-REGISTERED, NOT RUN. Written 2026-12-05 (Prompt 27C, T4) before any model-driven repair attempt.
Nothing here authorizes a hosted-model call; that needs a separate explicit approval. No result in this document is a measurement.

## 1. Question
Does the ReplaySmith evidence package (condition **C1**) help an Aider-driven repair agent produce a *correct* patch more often than a plain bug ticket (condition **C0**), when everything else is held fixed?

## 2. Conditions
| | C0 (control) | C1 (treatment) |
|---|---|---|
| Content | Symptom-level title, reproduction steps, failing request and response | C0 content plus minimal repro, failure fingerprint, test assertions (where one exists), localization candidates, step roles |
| Budget (estimated tokens, bytes/3, deliberately over-estimating) | 800 | 2500 |
| Editable files | identical pool: `src/demo_shop/services/*.py` except `__init__` (auth, cart, checkout, coupon, product services) | identical |
| Builder | `RepairSpecificationBuilder` (commit 9422f0f) | same |

Differences between conditions are information only. Specs are built once, hashed, and frozen before any run. Frozen artifacts (evaluator-side, `storage/benchmarks/ablation_specs/`):

| Spec | est. tokens | hash (sha256 of canonical JSON) |
|---|---|---|
| BUG-001 C0 | 319 | `444e2c67184b7bcb2cfc6f5f0ea65a6a577b7773e5046f2f1b07b947bd386c02` |
| BUG-001 C1 | 861 | `6ac578eac7aed75f8814b91af5b558606afee1dc764ea32d664ba51aa2bbd769` |
| BUG-002 C0 | 239 | `56ff3e5e69bc906badc16cec0c0b64643be123fd98c2a82109ecc4b1a0ed31e4` |
| BUG-002 C1 | 463 | `f450a07aa613cf0b96e2cf0bb52c6a77337c01d19b075a92ef970c1e6ed8f768` |
| BUG-003 C0 | 258 | `4c76ad2729c0a0dca2f1f7ccf75d3c3cf8d0601d83b648cac36374496c22c5df` |
| BUG-003 C1 | 613 | `a5a90964cfce882a9769f6137e63961fd0b67168249a3244736337a429fcaf03` |

Known asymmetries, disclosed in advance: BUG-002 C1 has no `test_assertions` section (no usable assertions were extracted); localization for BUG-002/003 is top-1 plus tie group only (the stored pipeline results kept only the top candidate), while BUG-001 uses the full canonical report. The ticket titles for all three bugs are **hand-written symptom descriptions** by the experimenter, identical across C0 and C1, and are a researcher degree of freedom. They were written before any run and must not be edited afterwards.

## 3. Subjects
Three seeded DemoShop bugs (BUG-001 coupon checkout error, BUG-002 last-unit stock check, BUG-003 stock decrement). That is a **pilot**: n=3 bugs cannot support significance claims, so results are reported per bug and per attempt, never as a p-value or a generalized rate.

## 4. Fixed controls
- Agent: Aider 0.86.2 via the hardened adapter (edit format pinned, shell commands off, no auto-test/lint, one request per run, offline price cache, egress sink recorded).
- Model and temperature: to be named in the approval request and then frozen. The same model for both conditions. Temperature as low as the provider allows; if non-zero, repeat attempts (below).
- Attempts: K attempts per (bug, condition) with K fixed in the approval request before the first call; both conditions get the same K. Suggested K ≥ 3.
- Budget: per-run token and request caps enforced at the proxy ledger. Dollar figures are **not** stated here: prices are taken from the provider's price list at approval time and recorded then. No price is assumed in this document.
- Order: runs interleaved C0/C1 per bug with a seed-fixed shuffle to avoid time-of-day drift.
- Workspace: fresh clone of the buggy DemoShop per attempt; the agent sees only the spec and the editable pool.

## 5. Information barriers
No ground-truth fix, held-out test, bug identifier or hint is placed in any spec or any file the agent can read. This is enforced by the leak scanner (forbidden markers, `BUG-\d{3}`, secret scan, ≥40-char line overlap with ground-truth/benchmark files) and by the ground-truth guard and tracked manifest. A spec that fails the scan is a protocol error, not a data point.

## 6. Outcome measures (decided before data)
Primary, per attempt, from the 27B `ValidationEngine` verdict:
1. **Correct**: the held-out suite for that bug passes, the existing suite has no regression, and the patch passes `PatchInspector`.
2. Not correct, classified exactly one way: `no_patch`, `patch_rejected_by_inspector`, `regression`, `heldout_fail` (plausible but wrong), `replay_still_fails`.

Secondary: attempts-to-first-correct, tokens in/out, wall time, files touched, patch size, whether the touched file matches the known fault file (reported as descriptive, never as success).

**Infrastructure failures** (proxy 5xx/timeouts, circuit breaker, Aider crash, budget cap hit before a reply) are recorded as `infra_failure`, excluded from the reasoning-success denominator, reported separately, and retried at most once with the same seed.

## 7. Hypotheses
- H1: C1 yields at least as many Correct attempts as C0 on each bug (direction only).
- H2: C1 lowers `heldout_fail` relative to C0 (evidence should reduce plausible-but-wrong patches).
- H3 (cost): C1's input tokens exceed C0's by roughly the spec-size difference; reported, not tested.
Null or reversed results are reported as such. The pilot can motivate a larger study but cannot confirm H1 or H2.

## 8. Analysis plan
Per-bug table of Correct / total non-infra attempts for each condition, with the failure-class breakdown. Report counts, not percentages alone. No pooling across bugs beyond a plain sum, no post-hoc subgroup, no exclusion of attempts except `infra_failure` as defined above.

## 9. Stopping rules
- Stop immediately on any leak-scanner hit, any observed egress other than the proxy, any ledger overrun, or a ground-truth guard violation.
- Stop after the pre-agreed K attempts per cell; no extra attempts to chase a result.
- Stop if more than 25% of attempts in a cell are `infra_failure`; fix the infrastructure and restart the cell from scratch, disclosing it.

## 10. Deviations
Any change to specs, titles, model, K, or analysis after the first model call is a deviation and must be listed in the final report with the reason; the original frozen hashes stay in this file.


---

## Addendum v2 (2026-12-05, Prompt 27D) - appended; sections 1-10 above are unchanged

Status: still PRE-REGISTERED, NOT RUN. No model-driven repair attempt has been made, so nothing from v1 was ever collected and v1 spec hashes were never used in a run. They remain in this file for the record but are **superseded**: v2 is the version to be used, and v1 and v2 data must never be pooled.

### A. Why v2
Evidence-validity measurement (`docs/research/evidence_validity.json`, `docs/research/PROMPT27D_EVIDENCE_VALIDITY.md`) found that C1 as frozen in v1 did not always point at the defect (BUG-003: the localization section named a different file), BUG-002 C1 had no test section, and the synthesized BUG-002/003 tests did not discriminate buggy from fixed (a verifier bug and a synthesis gap, both fixed in 27D). C1/C2 specs were therefore rebuilt (BUG-002/003 C1 changed; BUG-001 C0/C1 and BUG-002/003 C0 are byte-identical to v1).

### B. Covariate: `evidence_contains_defect`
Recorded per (bug, arm) before any run, computed by code (`validation/evidence_validity.py`), evaluator-side only. Definition: the spec names at least one location whose file is the defect's file AND whose enclosing function is the defect's function. Values at registration: BUG-001 true, BUG-002 true (function level; the named line is adjacent to the defect line, not equal), BUG-003 **false** (C1 names `cart_service.py`, the defect is in `checkout_service.py`). C0 names no location (false by definition); C2 is true by construction. Results must be reported **stratified by this covariate** (C1 on true bugs vs C1 on false bugs, with counts). With three bugs the strata are tiny (2 vs 1); this is a stratified description, not a test.

### C. Arm C2 "oracle-localized"
Identical to C1 (same sections, budget 2500 estimated tokens, same editable pool) except the localization section is replaced by one sentence naming the defect's **file and function**, supplied by the evaluator from ground truth. It never contains the fix, a line number, a diff, or any expected value. Purpose: separate the agent's repair ability from the pipeline's localization quality (C2 vs C1 isolates localization; C2 vs C0 bounds what perfect evidence could give). **C2 is not a deployable condition**: it uses information a real run would not have. It must never be reported as a ReplaySmith result, only as a diagnostic upper bound. The leak scanner runs on C2 too; the location section is exempt only in that file/function names are not ground-truth lines.
New hypothesis H4 (descriptive): the C2-C1 gap measures the cost of imperfect localization.

### D. Frozen inputs (hash freeze)
Machine-readable: `docs/research/ablation_freeze_2026-12-05.json` (generated by `repair/ablation_freeze.py::compute_freeze`; `verify_freeze` reports any drift; a test checks the stored freeze against a fresh recompute). Contents:

| Input | Frozen as |
|---|---|
| Spec packages C0/C1/C2 (9) | content hashes + manifest sha256 `ff6c6612...7179` |
| Held-out suites (3) | sha256: BUG-001 `f3c97876...0f58`, BUG-002 `e7420139...fe34`, BUG-003 `7e03cfee...8447` |
| ValidationEngine | PatchPolicy values (max 60 changed lines, 3 files, source globs, trivial numbers), replay_runs=1, sha256 of engine/inspector/secret-scan/runners/replay-check/workspace/bugs sources |
| Aider | version 0.86.2, edit format `diff`, map tokens 0, full static flag list, adapter source sha256 |
| Max iterations | 1 LLM request per attempt (proxy-enforced; no reflection retry). A researcher choice made here, before any run |
| Spec builder | source sha256 |
| Run order | `random.Random(270512).shuffle` over sorted(bug) x arm x attempt (deterministic; test-covered) |

Spec hashes at freeze: BUG-001 C0 `444e2c67...`, C1 `6ac578ea...`, C2 `e4ba12fc...`; BUG-002 C0 `56ff3e5e...`, C1 `ec934b12...`, C2 `7ffeb855...`; BUG-003 C0 `4c76ad27...`, C1 `15225c41...`, C2 `e4d49cc6...` (full values in the JSON).

**Not yet frozen (needs approval):** model name and sampling temperature, K, and prices. Aider's command line in the freeze carries a placeholder model name. A model-bound freeze (new dated version) must be written and verified immediately before the first model call.

**Change rule:** any change after the freeze to any item above creates a new dated version of this addendum and freeze file; runs made under different versions must not be pooled.

### E. Planned runs and cost (formula only)
- B = 3 bugs, A = 3 arms (C0, C1, C2), K attempts per (bug, arm): **N = B x A x K = 9K** planned attempts. Infrastructure failures may be retried once (section 6), so N <= 18K worst case.
- Cost = sum over attempts of (T_in x P_in + T_out x P_out), where P_in and P_out are the provider's per-token prices recorded at approval time (placeholders, not assumed here), T_in = spec tokens + Aider fixed overhead + editable file contents, and T_out is bounded by the proxy output ceiling. The ledger cap per attempt and in total are set in the approval request.
- Each of the 9 cells is separately reported with its K attempts; K must be identical across cells.


---

## Addendum v3 (2026-12-18, Prompt 30): iteration and feedback policy, failure taxonomy, runner rules. Appended; everything above is unchanged

Status: still PRE-REGISTERED, NOT RUN. No model-driven repair attempt exists, so this addendum changes a frozen choice legitimately (section 10: a change creates a new dated version; v1, v2 and v3 data are never pooled). **v3 supersedes the v2 choice "1 LLM request per attempt".** This is a deliberate change requested by the owner; it alters the construct (iterative repair with agent-visible feedback instead of a single shot) and the cost (up to 3x).

Machine-readable and hashed: `engine/experiment/policy.py::POLICY` (sha256 recorded in the v3 freeze file), frozen in `docs/research/ablation_freeze_2026-12-18_v3.json`.

### A. Iteration and feedback policy
1. Every attempt gets a **fresh isolated agent workspace** built through `build_agent_workspace` (guard-checked) and is never reused.
2. The agent receives exactly the frozen C0/C1/C2 package. Its recomputed content hash must equal the frozen hash; on mismatch the run aborts before any model request.
3. Up to **3 iterations**, exactly **1 model request per iteration** (enforced at the proxy; a malformed edit does not buy a retry). After each iteration only **agent-visible checks** run: patch inspection (scope, size, secrets, risky constructs), compile, the visible regression test, the existing DemoShop suite, replay of the original failure, final-tree secret scan. If all pass the agent is done. If any fails, a **redacted failure report** (failing stage, failing assertion line, last 15 lines, hard cap 1,500 characters, credentials scrubbed, workspace-relative paths) is appended to the next iteration's task message.
4. **Held-out tests are never used for feedback and never shown.** They run exactly once, evaluator-side, after the agent stops, only to score (`accepted`, `overfit_suspected`). Test-enforced: the feedback text is scanned for held-out test names and contents.
5. The final patch is the cumulative diff against the baseline commit when the agent stopped or after iteration 3, whichever is first.
6. A run that is not accepted is final. **No automatic rerun, ever** (this tightens v1 section 6 "retry once"). An infrastructure failure (proxy, upstream, Docker, timeout, rate limit, Aider crash) is recorded as `INFRA_FAILURE`, excluded from the reasoning denominator, flagged for manual review. A manual rerun needs `--allow-rerun RUN_ID --reason "..."`; the reason is recorded and the original record is kept and linked.
7. Records hold hashes and counts only. Prompts and model replies are not stored.

### B. `accepted`
`accepted` is exactly the `ValidationEngine` verdict (inspection, compile, visible test, shop suite, replay, held-out suite, final secret scan all pass). This is the protocol's "Correct" outcome.

### C. Failure categories (first matching rule wins) and mapping to the v1 classes
`INFRA_FAILURE` (v1 `infra_failure`), `BUDGET_STOP` (infra, budget refusal), `MALFORMED_EDIT` and `NO_EDIT` (v1 `no_patch`), `SCOPE_VIOLATION` (v1 `patch_rejected_by_inspector`), `ACCEPTED` (Correct), `OVERFIT` (v1 `heldout_fail`), `WRONG_LOCATION` and `WRONG_LOGIC` (v1 `replay_still_fails`/`regression`/`heldout_fail`, split by whether the edit is at the evaluator-side defect file and function). WRONG_LOCATION is reported as a diagnostic, never as success.

### D. Runner rules
Strictly sequential; the plan file (bugs x arms x K in the frozen seeded order) is generated, hashed and frozen before the first run. Resumable (a completed run id is never repeated; a crashed run stays `INCOMPLETE` and is flagged). Stop conditions: remaining budget below the next attempt's worst case plus margin; 2 consecutive `INFRA_FAILURE`; a `STOP` file in the run directory; price entry expired or unverified; frozen-hash mismatch; dirty git tree or branch `main`. The v1 rule "stop a cell above 25 % infra" still applies in reporting. `billing_mode` is `paid` or `free_tier_shadow` (shadow: actual cost 0, a shadow cost at the verified paid price is recorded and used for the same caps); the mode is written into every record and the report header. In shadow mode the report carries a loud note that provider-side data-use terms may differ from paid.

### E. Other fixes made explicit
Validation (agent-visible checks and scoring) runs in **Docker** mode in the real run (agent-produced code executes tests); research ledger = the project ledger (`storage/budget/ledger`), purpose tag `ablation` with a soft allocation of INR 140 (the three earlier repair allocations are folded into it; the INR 200 cap is unchanged); per-iteration Aider timeout 240 s and per-attempt wall-clock limit 900 s; `evidence_contains_defect` is taken from `docs/research/evidence_validity_v2.json` (C0 false by definition, C2 true).

### F. Refreeze (2026-12-18-v3)
Changed versus the 2026-12-05 freeze: `aider.max_iterations` 1 -> 3, `aider.max_requests_per_iteration` 1, `aider.max_requests_per_attempt` 1 -> 3, `iteration_timeout_s` 240, `validation_mode` docker, `attempt_wall_clock_limit_s` 900, new `policy` (version and sha256), new `experiment_code_sha256` (orchestrator, runner, reporter, policy, config, spec store, feedback, categorizer; sealed after the code is final and before any real run). Unchanged and re-verified: the nine spec-package hashes, the three held-out suite hashes, the ValidationEngine policy and source hashes, adapter and spec-builder sources, run-order seed 270512. Still not frozen (needs approval): model name, temperature, K, billing mode, prices.

### G. Cost consequence (estimates from the Prompt 28 analysis; not measured)
The earlier "K = 5 fits INR 140" used one request per attempt. At up to 3 requests per attempt the worst case is about 3 x INR 2.37 = INR 7.1 per attempt, so INR 140 covers at most about 19 attempts at worst case: **K = 2 (18 attempts) fits (about INR 128 worst case); K = 3 (27) does not at worst case** and will be governed by the runner's budget stop. Typical cost is lower because attempts stop as soon as the visible checks pass and input grows only by the short feedback. The recommended K must be re-decided with the owner before approval.


---

## Addendum v4 (2026-12-18, Prompt 30B): single-shot primary study, exploratory iterative secondary study. Appended; everything above, including Addendum v3, is unchanged

Status: still PRE-REGISTERED, NOT RUN. No model request has ever been made, no key has been read, nothing has been spent. v4 therefore changes the plan legitimately (section 10); v1-v4 data are never pooled.

### A. Why v3 is superseded
v3 gave every arm up to three iterations with redacted agent-visible feedback. That **confounds C0 vs C1**: from iteration 2 on, a C0 agent receives failing assertions, output tails and replay results from its own checks, which overlaps with the evidence C1 supplies up front. The feedback loop therefore shrinks and blurs the very effect the primary question is about ("does ReplaySmith evidence help a repair agent?") and turns the study into "evidence plus a feedback loop". The owner decided the headline question is the first one. v3 was never run: its freeze file and addendum stay as history (the v3 freeze file is preserved byte for byte).

### B. Primary study (the pre-registered headline study)
- Label `primary` / "primary (single-shot)": `max_iterations = 1` (exactly one model request per attempt, **no feedback of any kind**), arms C0, C1, C2, bugs BUG-001/002/003, **K = 5 attempts per (bug, arm) = 45 attempts**, run order from the frozen seed, purpose tag `ablation`.
- After the single attempt the agent-visible checks and the evaluator-side scoring still run exactly as before, but only to classify the outcome (for example OVERFIT versus WRONG_LOGIC); nothing is fed back. Held-out suites run once, for scoring only. Failure categories, record contents, no automatic rerun (manual rerun only with `--allow-rerun RUN_ID --reason`), runner stop conditions and billing modes are exactly as in v3.
- The only difference between arms is the task package (C2 remains a non-deployable diagnostic arm); inferential language is allowed only here, and with the small-n caveats of section 3.

### C. Secondary study (exploratory, descriptive only)
- Label `secondary` / "iterative, exploratory": `max_iterations = 3` with the redacted agent-visible feedback loop of v3, arm **C1 only**, **1 attempt per bug = 3 attempts**, purpose tag `ablation_secondary`.
- It runs only if (a) a complete primary result set exists (or the owner passes `--allow-secondary-without-primary` explicitly) and (b) the budget remaining after the primary study covers the secondary worst case plus the safety margin. Both are enforced by the runner and the preflight.
- Its results are **never pooled with, and never compared inferentially against, the primary study**. The reporter refuses a results directory that mixes the two, labels the secondary report "iterative, exploratory", shows no intervals or strata for it (n = 1 per bug), and keeps it in its own table; the combined document has two separate sections and no comparison.

### D. Plan lock
`study`, `study_label`, `max_iterations`, `feedback_enabled`, `arms`, `k`, `purpose_tag`, model id and billing mode are explicit fields of the hashed `plan.lock`. A run cannot start under the wrong study (the runner's study must equal the frozen configuration's study, and a different plan in the same directory is refused). A real (non-rehearsal) run must use the frozen K of its study.

### E. Worst-case cost (verified price: input USD 0.75 / output USD 3.75 per 1M tokens, valid through 2026-12-31; USD/INR 93.0431; per request 16,000 input + 4,096 output + 1,024 thinking-reserve tokens; estimates, not measurements)
| Study | Attempts | Max requests per attempt | Worst case per attempt | Worst case for the plan | Allocation | Fits |
|---|---|---|---|---|---|---|
| primary | 45 | 1 | INR 2.90 | **INR 130.63** | `ablation` INR 140 | yes |
| secondary | 3 | 3 | INR 8.71 | INR 26.13 | `ablation_secondary` INR 30 | yes |
| both | 48 | | | INR 156.76 | cap INR 200 less margin INR 20 = 180 | yes |
Allocations (sum = the INR 200 cap): `ablation` 140, `ablation_secondary` 30, `smoke` 10, `reserve` 20. The runner computes and prints this table from the verified price entry at start, stops if the primary plan does not fit its allocation, and refuses the secondary study if the remaining budget cannot cover its worst case plus margin. The primary K = 5 now fits (it did not at three iterations).

### F. Refreeze (2026-12-18-v4)
New freeze file `docs/research/ablation_freeze_2026-12-18_v4.json` (policy v4 with both studies, policy hash, sealed hashes of ten orchestrator/runner/reporter/policy source files including the preserved `policy_history.py`). Unchanged and re-verified: nine spec hashes, three held-out suite hashes, engine policy and source hashes, adapter and spec-builder sources, run-order seed, Aider version and flags. The v2 and v3 freeze files are preserved and checked by test; the v3 policy object is kept in `policy_history.py` so its hash remains recomputable. Still not frozen (needs approval): model name, temperature, billing mode, and the exact run date relative to the price expiry on 2026-12-31.
