# v5 request-size reconciliation (2026-12-21)

Question raised by the owner: the cost table assumed about 10k input tokens per attempt, but the build reportedly targeted at least 25k and reported about 27k per bug's agent file set. Which figure is right?

## What was measured

`scripts/v5_measure_request_size.py` runs the **real** `AiderAdapter` (Aider 0.86.2, edit format and `map_tokens` read from the v4 freeze, which v5 reuses) through the **real** budget proxy against the **MOCK** upstream, for all 12 (bug, arm) pairs, on a workspace built exactly like the orchestrator builds it (leak-scanned, one commit). No key, no network, no model. Output: `storage/research/v5/request_size_measurement.json` (`plumbing_only=true`).

| bug | files given (n, est. tokens) | C0 | C0R | C1 |
|---|---|---|---|---|
| HB-001 | 6 files, 9,794 | 13,367 | 13,712 | 14,186 |
| HB-002 | 6 files, 6,147 | 9,503 | 9,769 | 10,182 |
| HB-003 | 6 files, 7,017 | 10,349 | 10,619 | 11,020 |
| HB-004 | 6 files, 9,162 | 12,659 | 12,914 | 13,278 |

The last three columns are the **proxy-side input-token estimate** (`bytes/3` of the JSON request), the number the budget reservation uses. Split of one request (HB-001, C0, estimated tokens): system prompt 1,238; file context 9,984; task message with Aider's appended format reminder 1,087; other framing 478.

## Which figure was right

* **Neither 27k nor 25k is supported.** The largest measured request is 14,186 estimated tokens (HB-001, C1). I could not find the 27k figure in any v5 document, commit message or artifact in the repository; it is **unverified**. (The whole `demo-shop-l/src` tree is about 50k estimated tokens, so 27k does not match "all files" either; the agent is given six files per bug, not the tree.) If a larger file set is wanted, it is a design change that would need a new pre-registration, not a measurement correction.
* The earlier table's rule (file tokens + spec ceiling + 2,000 assumed Aider overhead) gave 12.1k (HB-001, C0) and was applied as if it were *billed* tokens. Two errors partly cancel: Aider's real overhead is about 2.5k estimated tokens (system 1,238 + framing 478 + about 800 of appended reminder) instead of 2,000, which understates; but the estimator over-counts what the provider bills.
* **Billed versus estimated:** across the 45 v4 ablation requests, billed input was 0.7299-0.7435 (mean 0.736) of the proxy's estimate for the same request (ledger reserve vs reconcile rows, matched by request id). Applying that to the measured v5 sizes predicts **about 7.0k-10.4k billed input tokens per request** (HB-002 C0 lowest, HB-001 C1 highest). That calibration is an **assumption** for v5 (same estimator, same style of Python source, same Aider); every table in `V5_COST_PLAN_MEASURED.md` also shows the stress case with no calibration (billed = estimate).
* If 27k billed tokens per request were real, the input alone would cost about INR 1.9 per attempt at the intro price, as the owner computed. At the measured 7.0k-10.4k it costs INR 0.4-0.7.

## Consequence for the plan

See `V5_COST_PLAN_MEASURED.md` (regenerated from these measurements; the older `V5_COST_PLAN.md` is kept as history). At the intro price every combination of S in {2, 3} bugs and K in {4, 5, 6} passes the E8 plan check, including both stress cases (largest total INR 127.28 against INR 187.56 usable). K = 5 therefore passes E8 and is the recommended K; K = 4 is the fallback only if the plan is re-priced to the 2027 price (K = 5 with S = 3 then fails only in the most pessimistic stress cases: no calibration and output 514 at INR 188.58, or output 1,028 with no calibration).
