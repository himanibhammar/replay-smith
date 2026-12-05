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
