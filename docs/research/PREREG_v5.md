# PRE-REGISTRATION v5: harder-bug study with arms C0, C0R, C1

Status: **written, NOT frozen, nothing has been run.** Dated 2026-12-20. Branch `v5-build`. It supersedes the draft `PREREG_DRAFT_harder_bug_study.md` where they differ (arms and the cost model). It becomes binding only when the freeze files v5a and v5b exist and are committed; this document is committed before any other study document and before any pilot request. v4 results are never pooled with v5 results.

## 1. Question and why a new study
The v4 primary study (45 attempts, `docs/research/PRIMARY_STUDY_VALIDITY_AUDIT.md`) was at ceiling: 44/44 completed attempts accepted, one byte-identical patch per bug in every arm, and the source the agent saw contained the benchmark gate and annotation comments. It therefore did not answer "does ReplaySmith evidence help a repair agent?". v5 asks it on bugs that a ticket-only agent can fail, in a workspace with no benchmark artefacts.

## 2. Arms (exact definitions; nested, C0 inside C0R inside C1)
The editable file set is fixed per bug and **identical across arms**, so arms differ in information only. Repo map stays off, as in v4. Builder: `engine/repair/spec_builder_v5.py`.

| Arm | Content | Explicitly absent |
|---|---|---|
| **C0** plain ticket | symptom-level title; the observed request (method, path) and its HTTP status; the ordered list of recorded requests as `METHOD path -> status`; the fixed instruction text | server message text, request bodies, response bodies, any ReplaySmith output |
| **C0R** raw observations | C0 **plus** every recorded request body in original order (credentials redacted by the existing redactor) and the redacted body of the failing response | minimisation, fingerprint, necessity labels, localisation, synthesised assertions |
| **C1** ReplaySmith evidence | C0R **plus** the output of the unchanged pipeline run on the same recording: ReplayDD 1-minimal reproduction, failure fingerprint, assertions of the synthesised regression test, spectrum-based localisation (top locations with tie sizes), step roles ESSENTIAL / NOISE / UNCLEAR | the retired TRIGGER label (never shown); any tuning on these bugs; the evaluator's defect location |

C2 (oracle-localised) stays in the v4 code but is **not** part of v5. Because the arms are nested, C1 − C0R isolates what ReplaySmith's processing adds to the same raw information; C0R − C0 isolates "more raw information"; C1 − C0 is the total. Token budgets (estimator bytes/3): C0 ≤ 900, C0R ≤ 2200, C1 ≤ 3800. Every package is leak-scanned against both ground-truth areas; a hit aborts the build.

## 3. Candidate bugs and provenance
Four candidates on the derived reference app `demo-shop-l/` (a copy of DemoShop plus shipping, loyalty, returns, audit, reports, sessions, stock reservation, cancellation, payment authorisation and a pricing/tax ledger; its clean suite passes and no added module mentions the benchmark).

| ID | Defect (evaluator-side only; not shown to agents) class | Trigger needs | Failure |
|---|---|---|---|
| HB-001 | stale state across cart edit and checkout (two files) | add items, apply coupon, remove an item | checkout HTTP 400 |
| HB-002 | state side effect across order cancellation and inventory (two files) | order, cancel, add again | add-to-cart HTTP 400 |
| HB-003 | rounding boundary / ledger integrity (two files) | two or more lines with a coupon | checkout HTTP 500 |
| HB-004 | session ownership after token refresh (two files) | add item, apply coupon, refresh, checkout | checkout HTTP 409 |

**Provenance and author-bias disclosure.** All four bugs, their reference fixes, wrong patches, visible tests and held-out suites were authored by the coding agent (Claude Sonnet 5.5, a model from the same family as the one that may repair them) on 2026-12-20, with no model run and no pilot data seen. The same party also wrote the reference app and the evidence arms' wording. Bugs are therefore likely to resemble defects that a model of this family finds natural, and the held-out suites encode the author's idea of correctness. No second author reviewed them. This is a limitation, not a mitigation.

Per bug (stored under `storage/benchmarks/ground_truth_v5/`, never in an agent workspace, never in any UI/API response): injection patch (tracked copy in `demo-shop-l/benchmarks/injected/`), reference fix, one visible regression test, a held-out suite of at least 8 tests (at least 3 that a plausible overfit patch must fail), at least 3 wrong patches that pass the visible test and fail held-out. The reference fix must be accepted by the ValidationEngine in Docker mode and the wrong patches rejected; results are in `docs/research/V5_BUG_VALIDATION.md`.

## 4. Workspace (design requirements D1-D7 from the draft, all kept)
New builder `engine/validation/v5_workspace.py`: from `demo-shop-l`, no seeded-bug gate, no annotation comments, no bug ids, no BUGGY/FIXED text, no ground truth, a **single-commit** git history. A leak scan derived at runtime from the evaluator-side data (`v5_leakscan.py`) runs before every attempt and aborts it on any hit. Files given to Aider are fixed per bug, identical across arms, include the defect files **and at least three non-defective neighbours**, and are recorded with a hash. Attempt records carry the baseline tree hash, the patch SHA-256 and the patch text (evaluator-side, git-ignored).

## 5. Calibration pilot (C0 only)
- Arm C0, same model, billing mode, Aider version and flags, edit format, single shot; K_pilot = 4 per candidate (16 attempts); seeded random order; sequential.
- **Selection rule (fixed now):** a candidate is eligible iff (a) its reference fix passes the ValidationEngine **and** the held-out suite, and (b) its C0 pilot acceptance is at most 3 of 4. Keep up to three eligible candidates, ordered by lowest C0 pilot acceptance, then by candidate number. **If fewer than two are eligible the study is not run** and the pilot is reported as the result.
- **Selection-bias disclosure (will appear in the report):** bugs are chosen because C0 struggled on them, so conclusions apply to bugs a ticket-only agent finds hard, not to bugs in general; the pilot C0 rate is biased low by selection and regresses to the mean, which is why pilot attempts are excluded from the main analysis and C0 is re-measured on fresh attempts; bugs authored by the same party are likely to share blind spots with the model.
- Pilot records are reported in a separate table and are never pooled with main-study records.

## 6. Main study
Selected bugs S (2 or 3) x arms C0, C0R, C1 x K fresh attempts, single shot, no feedback, no automatic reruns, seeded random order, sequential, resumable; infrastructure failures are flagged for manual review. The laptop must stay awake on AC **and** battery for the whole run (a sleep during v4 caused its only infrastructure failure). K is chosen after the pilot cost is known (see `V5_COST_PLAN.md`) and written into the v5b freeze.

**Outcomes.** Primary: acceptance (held-out suite) per arm. Secondary: overfit rate, failure category, wrong-location rate, tokens and INR per attempt. Reported per bug and pooled over bugs, stratified by `evidence_contains_defect` (evaluator-side, recorded per bug and arm), with Wilson 95% intervals, explicit denominators, and risk differences C1-C0, C1-C0R and C0R-C0 with Newcombe-style intervals. Descriptive only: no p-values.

**Interpretation rules (fixed now).**
1. A difference counts as "suggestive" only if the intervals for the two arms do not overlap on the pooled data **and** the direction is the same in every selected bug.
2. "ReplaySmith processing helps" additionally requires the C1 vs C0R difference to be suggestive; if C1 > C0 but C1 ≈ C0R the finding is "more raw information helps, ReplaySmith processing does not add to it".
3. If C0 is again at or near ceiling on the selected bugs (≥ 90% pooled), the report says the study did not discriminate.
4. With K this small a null result is "not shown", never "no effect".

## 7. Known caveats stated in advance
- **Thinking tokens unverified.** The OpenAI-compatible endpoint reported no thinking tokens and total = prompt + completion in every v4 request and in the one controlled request; whether thinking is billed but hidden is unknown pending a comparison with the AI Studio usage page. Plans use a conservative 1.5x multiplier on locally computed cost. All costs are "locally computed, not Google-verified".
- **Shared API key.** Usage is recorded at the upstream boundary by `engine/budget/usage_log.py`; Google-side totals include other projects' use of the key.
- **Intro price ends 2026-12-31**; the 2027 price is 2x. Price and FX are re-verified from official pages on the day of any freeze, not before.
- Single reference app family (DemoShop-derived), synthetic bugs, one model, small K, same-author held-out suites, hosted-model nondeterminism, ReplayDD v2 not adopted, TRIGGER retired. No generalisation claim.
- The replay failure detector only recognises HTTP status ≥ 400; silent wrong-value 200 responses are out of scope for v5.

## 8. Freeze and run procedure
1. v5a (pilot) freeze: hashes of code, bug registry, injection patches, held-out suites, C0 packages, Aider version and flags, edit format, model id, price/FX entries, pilot plan (arm, K_pilot, seed); plan lock hashed. **Not created in this work.**
2. Run the pilot only; commit the selection record (candidate, C0 accepted/4, eligible, selected) before anything else.
3. v5b (main) freeze: adds the selected bugs, C0/C0R/C1 packages, K, run-order seed, reporter version and these analysis rules; nothing in v5b may depend on a main-study outcome.
4. Stop on any frozen-hash mismatch, dirty tree, `main` branch, price expiry, budget limit, `STOP` file, or two consecutive infrastructure failures. Any change after a freeze creates a new dated version and invalidates earlier runs for pooling.
5. The application cap is INR 250 for the project (about INR 37.44 spent at the time of writing) with a 10% safety margin; per-attempt reservations are still enforced by the budget manager at runtime.

---

## Addendum 2026-12-21: owner decisions encoded (appended; nothing above is rewritten; still no freeze, no run)

Written and committed **before** any freeze tooling. These are decisions by the owner, not results.

1. **E8 approved, with four additions.** (a) The main-study plan-level check uses the pilot-measured mean cost per attempt x 1.5 x planned attempts against the usable budget left after the pilot; the C0R and C1 input deltas over C0 are **added explicitly from sizes measured** with the real Aider adapter against the mock upstream (`storage/research/v5/request_size_measurement.json`), not assumed (code: `engine/experiment/plan_v5.py`). (b) **Mid-main checkpoint:** after the first 9 main attempts the runner compares actual to projected cost for those attempts and stops automatically, waiting for the owner, if actual exceeds 1.25 x projected. (c) **Thinking tokens:** the pilot's raw usage rows (`logs/gemini_usage`) decide the question. If total minus prompt minus completion is greater than 0 in any pilot row, a *corrected cost column* is added (history is never edited) and the plan is recomputed before the main freeze. (d) The per-request worst-case reservation, refusal before the upstream, no retries and the circuit breaker are unchanged.
2. **K.** K = 5 if it passes E8 on the measured sizes, otherwise K = 4. On the measured sizes K = 5 passes at the intro price for S = 2 and S = 3 including both stress cases (`V5_COST_PLAN_MEASURED.md`, `V5_TOKEN_RECONCILIATION.md`). Arms C0, C0R, C1 only (C2 stays in code, not in the plan). Selected bugs: up to three, by the fixed selection rule in section 5.
3. **Pilot checkpoint.** The pilot pauses after its first 3 completed attempts and reports measured input/output tokens, cost per attempt and the raw usage fields; it continues only when the owner types "continue".
4. **Billing and budget.** Paid mode; application cap INR 250 for the project with the 10% margin; usable budget is recomputed from the ledger at every check. Costs stay "locally computed, not Google-verified". The intro price ends 2026-12-31; price and FX are re-verified from official pages on freeze day only.
5. **Request-size correction.** The earlier cost table assumed 6.1k-9.8k tokens of files plus a 2,000-token Aider overhead. Measured proxy-side estimates are 9.5k-14.2k per request (billed about 0.736 of that on the v4 evidence). The claim of about 27k tokens per bug's file set is not supported by any repository artifact. The measured sizes replace the assumption everywhere.

## Addendum 2026-12-21 (b): design requirement D7 was NOT met (appended; nothing above is rewritten; still no freeze, no run)

Recorded before the v5a freeze so the study cannot be read as having met D7.

1. **D7 was not met.** The measured agent file context is **6,147 to 9,794 estimated tokens per bug** (HB-002 lowest, HB-001 highest); full request estimates are **9.5k to 14.2k**. The earlier figure of "about 27k" was wrong: no repository artifact supports it (`V5_TOKEN_RECONCILIATION.md`). The v5 bugs therefore do not reach the file-context size D7 aimed for.
2. **Safeguard against ceiling.** Because the workspace is smaller than intended, a bug can still be too easy for the model. The pilot's fixed selection rule (section 5: eligible only if C0 pilot acceptance is at most 3 of 4) is the safeguard; fewer than two eligible bugs means the main study is not run and the report says "no discriminating bug found". Selection bias from this rule remains disclosed as in section 5.
3. **K for the main study** is fixed at the **v5b freeze** from the pilot's measured cost per attempt under the E8 rule (default K = 5; K = 4 if K = 5 does not fit E8).
