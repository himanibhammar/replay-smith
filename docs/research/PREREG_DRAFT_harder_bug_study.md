# PRE-REGISTRATION DRAFT: harder-bug study (v5)

Status: **DRAFT, not frozen, nothing has been run.** Written 2026-12-20 after `docs/research/PRIMARY_STUDY_VALIDITY_AUDIT.md`. No model call, key read, bug authoring or code change was made to produce it. It becomes binding only when the v5 freezes described in section 9 are written and committed.

## 1. Why a new study
The v4 primary study (45 attempts) was at ceiling: 44/44 completed attempts accepted, and each bug received one byte-identical patch in all three arms. The source visible to the agent also contained the benchmark gate and annotation comments, and for BUG-001 the correct `else` branch. The question "does ReplaySmith evidence help a repair agent?" is therefore still open. This study asks it on bugs where a plain ticket alone is not enough and where the agent's workspace contains no benchmark artefacts.

## 2. Design requirements that come from the audit
| # | Requirement | Reason (audit finding) |
|---|---|---|
| D1 | The agent workspace has **no** `bug_mode` gate, benchmark annotation comments, bug ids, "BUGGY/FIXED VARIANT" text or seeded-bug switch. A leak scan of the built workspace is a precondition of every attempt and is recorded. | gate and fix were visible in all arms |
| D2 | Each candidate bug spans **at least two files** and the correct fix needs a coordinated change, or a change in a file other than the one raising the symptom. | one-line, single-function fixes were found by every arm |
| D3 | **Distractor code**: at least three plausible but non-defective suspects in the files given (similar validation, similar arithmetic, a recently added helper). | a 659-line service layer fits in about 9k tokens and was read in full |
| D4 | **State-dependent trigger**: the failure only appears after a specific earlier sequence, so the single failing request does not reveal the cause. | gives C1's minimal reproduction something to add |
| D5 | **Vaguer ticket**: symptom and status class, the ordered steps, no server message text that can be searched for in the source. | the C0 server message was greppable in two of three bugs |
| D6 | The failure must surface as **HTTP >= 400** (the replay failure detector only recognises status >= 400). Silent wrong-value 200 responses are out of scope for this study. | known detector limit |
| D7 | Task context large enough that locating the defect is a real step: the files given total at least about 25k tokens, with repo-map still off. | tiny context removes the need for localization |

## 3. Candidate bugs (to be authored by the evaluator, not by the model)
Four candidates, authored and validated before the pilot. Descriptions are design intents only; no patches exist yet.
- **HB-1, coupon stacking across cart and checkout:** a percentage coupon is applied, then the cart quantity changes. The discount is recomputed in one place and not another, so checkout fails an invariant only after a specific edit sequence (cart, coupon and checkout modules).
- **HB-2, stock reservation leak:** a cancelled or partially failed checkout releases reserved stock twice (or never), so a later add-to-cart is rejected with 400. Spans product and cart modules and the order path.
- **HB-3, rounding boundary:** per-line versus per-order rounding of tax gives a total that violates a ledger invariant only for particular quantity and price combinations, surfacing as a 5xx integrity error.
- **HB-4, session and cart ownership:** a cart merged after a token refresh keeps the old owner id, so a later checkout is refused with 403/409. Spans auth and cart modules.

Per candidate, before it can enter the pilot: an injection patch, an evaluator-only reference fix, a visible regression test, a held-out suite of at least 8 tests (at least 3 that a plausible overfit patch must fail), at least 3 wrong patches that pass the visible test and fail held-out, and the reference fix accepted by the ValidationEngine in Docker mode. All of this lives under the evaluator-only ground-truth directory and never enters a workspace.

## 4. Clean workspace
The workspace is built by a new builder that starts from the reference app, removes the BUG-001 gate and its annotation comments (keeping the fixed behaviour; this is a derived copy, the canonical BUG-001 source file and its hash stay untouched), applies the candidate injection patch, and runs the D1 leak scan. The baseline tree hash and the SHA-256 of the final patch **and** its text (stored evaluator-side, not agent-readable) are recorded in every attempt record.

## 5. C0-only calibration pilot
- Arm C0 only, same model, billing mode, Aider version and flags, edit format, single shot.
- K_pilot = 4 attempts per candidate (16 attempts), run order seeded and randomised, sequential.
- **Selection rule (fixed now):** a candidate is eligible if (a) its reference fix passes the ValidationEngine and held-out suite, and (b) its C0 pilot acceptance is at most 3 of 4. Candidates at 4/4 are dropped as at ceiling. Among eligible candidates keep up to three, ordered by lowest C0 pilot acceptance and then by candidate number. If fewer than two are eligible the study is **not run** and the result is reported as "no discriminating bug found".
- **Selection-bias disclosure (will be stated in the report):** bugs are chosen because C0 struggled on them, so (1) conclusions apply to bugs that a ticket-only agent finds hard, not to bugs in general; (2) the pilot C0 rate is biased low by selection and regresses to the mean, which is why pilot attempts are **excluded** from the main analysis and C0 is re-measured on fresh attempts; (3) bugs were authored by the same team that built the evidence pipeline.
- Pilot records are reported separately and are never pooled with main-study records.

## 6. Main study
- Selected bugs S (2 or 3) x arms C0, C1, C2 x K = 10 fresh attempts, i.e. up to 90 attempts. Arms as defined in the v4 protocol: C0 plain ticket, C1 ReplaySmith evidence (reproduction, fingerprint, assertions, localization, step roles), C2 = C1 plus the evaluator-supplied defect location (diagnostic only, not deployable). Retired TRIGGER labels are not used.
- Evidence for C1 is generated by the existing pipeline from a recorded HAR of each new bug, with no tuning on these bugs; `evidence_contains_defect` is computed evaluator-side and recorded.
- Seeded random order, sequential, one request per attempt, no feedback, resumable, no automatic reruns; infrastructure failures flagged for manual review (the laptop must stay awake on AC power: a sleep during v4 caused the one infrastructure failure).
- **Pre-registered outcomes:** primary = acceptance (held-out) rate per arm; secondary = overfit rate, failure category, wrong-location rate, tokens and INR per attempt. Report per bug and pooled over bugs, stratified by `evidence_contains_defect`, with Wilson 95% intervals, explicit denominators, and risk differences C1-C0 and C2-C0 with Newcombe-style intervals. Descriptive only: no p-values, no claim of generalisation.
- **Interpretation rules (fixed now):** a difference counts as "suggestive" only if the intervals for C1 and C0 do not overlap on the pooled data and the direction is the same in every selected bug. C2 versus C1 isolates localization quality from repair ability. If C0 is again at or near ceiling the report says the study did not discriminate.

## 7. Plan cost at the measured per-attempt cost
Measured in v4 (45 requests, intro price): mean **INR 0.8307**, max INR 1.0581, mean 9,336 tokens in and 514 out per attempt (easy bugs, about 9k-token context). Reservation per attempt in the frozen policy: INR 2.902945 (1,024 thinking-token reserve). Spent so far: INR 37.38 of the INR 200 cap, subject to the thinking-token reconciliation in the audit.

Plan size: pilot P = 4 x (candidates) = 16; main M = |S| x 3 x K = 90 for |S| = 3, K = 10. Total N = 106. Cost = N x c, where c is the per-attempt cost.

| Scenario for c | Price regime | N = 106 (K = 10) | N = 70 (K = 6) |
|---|---|---|---|
| A: as measured, INR 0.83 | intro price, runs on or before 2026-12-31 | INR 88.1 | INR 58.1 |
| B: 1.5x tokens (larger context), INR 1.25 | intro | INR 132.1 | INR 87.2 |
| C: 2.5x tokens, INR 2.08 | intro | INR 220.1 | INR 145.4 |
| A at the price from 2027-01-01 (input $1.50, output $7.50: 2x), INR 1.66 | later | INR 176.1 | INR 116.3 |
| Worst-case reservation, INR 2.9029 | either | INR 307.7 | INR 203.2 |

Budget reading: remaining cap about INR 162.6 minus the INR 20 margin leaves about INR 142.6. Scenarios A and B fit at the intro price; C and the later-price K = 10 case do not, and **the plan-level worst-case check used by preflight (N x reservation) would fail for any N above about 49** unless the reservation, allocation or the check is re-decided (a policy change, see E8). Because the intro price ends after 2026-12-31, the study should either run by then (not realistic given authoring and validation of new bugs) or be planned at the later price; the budget must be re-verified from the official page on the day of freeze. The per-attempt figure for harder bugs is an assumption until the pilot measures it; the pilot (16 attempts, about INR 13 to 33 across A-C at the intro price) also serves as the cost measurement, and the main K is fixed from it before the main freeze. Time: about 2 minutes per attempt including pacing, i.e. roughly 3.5 to 4 hours for N = 106.

## 8. Engine and data changes required
"Sealed" = covered by the v4 freeze hashes (`experiment_code_sha256`, `validation_engine.source_sha256`, spec/held-out/Aider hashes). Editing any of them invalidates v4 runs for pooling and needs v5.

| # | Change | Touches sealed v4 files? |
|---|---|---|
| E1 | Clean-workspace builder as a **new module**, plus a registry switch so the orchestrator uses it | New module: no. The orchestrator call site and `validation/workspace.py` are sealed: **yes (orchestrator.py)** |
| E2 | Register HB candidates (bug specs, injection patches, defect locations) | `validation/bugs.py` is sealed: **yes** |
| E3 | New held-out suites, reference fixes, wrong patches, visible tests (evaluator-only data) | Held-out hash set changes: **yes** (new hashes, existing BUG-001..003 entries unchanged) |
| E4 | Spec packages C0/C1/C2 for the new bugs from a recorded HAR | New files and a new spec manifest hash: **yes** (manifest) |
| E5 | Persist counts-only raw upstream usage (prompt, completion, reasoning, total) per request | Budget code (`upstreams.py`, proxy/ledger): not in the v4 experiment list, but treat as **v5** to keep one change record |
| E6 | Record baseline tree hash and the final patch text hash and text (evaluator-side) in attempt records | `orchestrator.py`: **yes** |
| E7 | Workspace leak scan (D1) as a pre-attempt check that aborts the attempt | `orchestrator.py` / `checks.py`: **yes** |
| E8 | Reservation and plan-level worst-case policy re-decision for larger N and larger inputs | `policy.py`, `config.py`: **yes** |
| E9 | Pilot mode (C0-only plan) and selection record file | `runner.py`, `reporter.py`: **yes** |
| E10 | Replay detector for silent wrong-value 200 responses | **Not required** (D6 avoids it); if added later it is `replay_check.py`: yes |

The ground-truth directories, existing BUG-001..003 artefacts, canonical hashes and the v2/v3/v4 freeze files stay untouched.

## 9. Sealing and freeze procedure (v5)
1. Branch from the audited state; record base commit; tree clean.
2. Author candidate bugs, held-out suites, reference fixes and wrong patches evaluator-side; validate them with the ValidationEngine; no model involved.
3. Implement E1-E9; run the full suites; run the D1 leak scan on every candidate workspace.
4. Re-verify price and FX from official pages on the day; record sources and dates; decide E8; compute the plan cost from section 7.
5. **Freeze v5a (pilot):** hashes of code, candidate bug registry, injection patches, held-out suites, C0 specs, Aider version and flags, edit format, model id, price and FX entries, pilot plan (arm, K_pilot, seed). Plan lock hashed.
6. Run the pilot only. Write the selection record (candidate, C0 accepted/4, eligible, selected) as a committed file before anything else happens.
7. **Freeze v5b (main):** adds selected bugs, C0/C1/C2 specs, K, run-order seed, reporter version, analysis rules from section 6. Plan lock hashed. Nothing in v5b may depend on a main-study outcome.
8. Run the main study; stop on any frozen-hash mismatch, dirty tree, `main` branch, price expiry, budget limit, `STOP` file, or two consecutive infrastructure failures.
9. Any change after v5a or v5b creates a new dated version and invalidates earlier runs for pooling. v4 results are never pooled with v5 results.

## 10. Open decisions for the owner
- Whether to author four candidates or fewer; who authors them (a second person would reduce author bias).
- K for the main study after the pilot cost is known, and whether to wait until the 2027 price is in force.
- Whether to extend the failure detector (E10) to allow silent wrong-value bugs, at the cost of another sealed change.
- The thinking-token reconciliation (audit section 3) should be settled before any new spend.
