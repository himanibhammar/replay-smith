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
