# Validity audit of the real primary study (Prompt 36, 2026-12-20)

Scope: `results/primary_real_2026-12-20` (45 records: 44 ACCEPTED, 1 INFRA_FAILURE; C0 15/15, C1 14/14, C2 15/15). Nothing was rerun, no model was called, no key was read, no frozen file or result file was changed. Evidence: `scripts/audit_primary_study.py` (evaluator-side; counts and short identifiers only) writing `docs/research/primary_study_audit_data.json`; result-file hashes in `docs/research/primary_study_manifest.json`.

## Verdicts
| Question | Verdict |
|---|---|
| Is the benchmark discriminating between C0, C1 and C2? | **No.** Ceiling effect: every completed attempt passed, and every attempt on a bug produced the byte-identical patch, in all three arms. The study cannot say whether evidence helps. |
| Did the agent see the bug gate or an explanation? | **Yes, for every bug and arm.** `checkout_service.py` is one of the five files given to Aider in every arm. It contains the BUG-001 `bug_mode` gate, the benchmark annotation comments (`Controlled Benchmark Defect: BUG-001`, `BUGGY VARIANT`, "erroneously treated ... as a percentage") and the correct `else` branch. For BUG-001 the whole diagnosis and the fix are in the visible source. |
| Is cost accounting complete? | **Not proven.** The ledger is internally consistent, but `thinking_tokens = 0` is by construction and raw upstream usage was not stored for the 45 requests. The true cost may be higher than INR 37.38 (bounded below at INR 53.46 only under the reservation's own thinking assumption). One reading from the AI Studio billing page settles it. |

## 1. Workspace visibility audit
Method: the study's own builder (`build_agent_workspace` with the same injection patch, line-ending normalisation and baseline commit as `RepairOrchestrator.run_attempt`) was replayed once per bug. The baseline commit hash is **not recorded** in the result records and the study's temporary workspaces no longer exist (removed, or left as empty `.git` shells), so a byte comparison against the study's own baseline is not possible. Indirect confirmation: for BUG-002 and BUG-003, applying the evaluator's reference fix on the rebuilt baseline and diffing with the orchestrator's recipe reproduces the agents' patch hash exactly (the diff header carries blob hashes, so the rebuilt baseline files equal the study's for those bugs). No such confirmation exists for BUG-001.

| | BUG-001 | BUG-002 | BUG-003 |
|---|---|---|---|
| (f) workspace | 49 files, 3,716 Python lines (incl. 8 test files), 1 git commit (the baseline) | same | same |
| defect location (evaluator) | `checkout_service.py`, `process_checkout` | `cart_service.py`, `add_item_to_cart` | `checkout_service.py`, `process_checkout` |
| (a) `bug_mode` / seeded-bug identifiers in the workspace | 17 hits in `conftest.py`, `config.py`, `main.py`, `checkout_service.py`, `admin_reset.py`, `test_auth.py` | identical (the BUG-001 gate is part of the main tree) | identical |
| of those, in the five files given to Aider | `checkout_service.py` lines 128-129 (`bug_mode`, `BUGGY`) | same (unrelated distractor for this bug) | same, in the file and function that BUG-003 defects |
| (b) benchmark annotation comments (the UI's matcher) | 4: `config.py:48`, `checkout_service.py:126, 129, 130` | same 4 | same 4 |
| (c) reference fix lines present verbatim | the correct line `discount_amount = self.coupon_service.calculate_discount(coupon, subtotal)` is the visible `else` branch | 0 of 2 | 0 of 3 |
| (c) held-out test file or function names in the workspace | none | none | none |
| (c) fix or held-out content in git history | history is one baseline commit; none | none | none |
| (d) ticket names the defect file / function | C0: no / no. C1: yes / no. C2: yes / yes | C0: no / no. C1: yes / no. C2: yes / yes | C0: no / no. C1: **no / no**. C2: yes / yes |
| (e) files Aider was given | the same five `*_service.py` files in every arm: auth, cart, checkout, coupon, product. Aider repo-map is off (`map_tokens = 0`), so files outside that list were not mapped | same | same |

Ticket and spec text per arm is stored (agent-visible by design) in `storage/benchmarks/ablation_specs_27d/<bug>/<arm>.json`; content hashes in the audit data. C0 is the recorded ticket: observed status, server message, the ordered steps with statuses, the failing request body, and the instruction "smallest change ... only in the files you were given". C1 adds the minimal reproduction, failure fingerprint, test assertions, localization and step roles. C2 is C1 plus the evaluator-supplied defect location (BUG-001: spec 861 tokens for C1, 789 for C2; C0 319).

Further findings:
- The C0 server message is greppable in the given source: BUG-001's text (`...Financial ledger integrity violated`) appears in the buggy branch's `HTTPException` message; BUG-002's `Insufficient stock for` appears in `cart_service.py`. BUG-003 was not checked.
- **Validity finding (plainly):** the `bug_mode` gate, the annotation comments and the correct `else` branch are visible to the agent for BUG-001, and the same gate is visible (as a distractor) for BUG-002 and BUG-003. That also means "C0 has no localization" is false in practice: the five given files total roughly 9k tokens and the C0 ticket's quoted message pinpoints the code.
- Whether the model actually read lines 126-131 cannot be shown from stored data (prompts are not stored). Input is 9.0-9.7k tokens per request, consistent with the five whole files being sent; this was not independently verified.

## 2. Difficulty indicators
| Bug | Attempts with a patch hash | Unique patch hashes | Arms sharing the single patch | Files / functions edited | Mean tokens in / out (C0, C1, C2) |
|---|---|---|---|---|---|
| BUG-001 | 15 | **1** | C0, C1, C2 | `checkout_service.py` / `process_checkout` | 9133 / 937, 9685 / 651, 9601 / 644 |
| BUG-002 | 15 | **1** | C0, C1, C2 | `cart_service.py` / `add_item_to_cart` | 9040 / 348, 9305 / 327, 9291 / 304 |
| BUG-003 | 15 | **1** | C0, C1, C2 | `checkout_service.py` / `process_checkout` | 9077 / 337, 9457 / 579, 9439 / 495 |

- The patch text of an attempt was not stored, only its SHA-256, so diff similarity and line counts cannot be read from the results. They were obtained indirectly:
  - **BUG-002 and BUG-003:** the agents' single patch is **byte-identical to the evaluator's reference fix** (`fix.patch` and `patches/correct_fix.patch`), which is one line removed and one added. 30/30 attempts, including C0.
  - **BUG-001:** the single patch is **not** byte-identical to the reference `correct_fix.patch` (it differs, for example in what remains of the removed block's comments); four plausible variants I constructed also did not match. Its content is unrecoverable from stored data. It touched only `process_checkout` and passed the held-out tests.
- Output tokens per request: BUG-001 506-1,206 (identical patch hash, 2.4x spread), BUG-002 171-673, BUG-003 196-671. Input 9,040-9,685.
- Implications: deterministic identical output across 15 samples and three different prompts means the fix is trivially discoverable in a ~9k-token context, and the ticket alone suffices. Zero overfit, zero scope violations, one request per attempt. With no variance in the outcome, evidence arms cannot be separated, and `evidence_contains_defect` (C0: 0 of 15 attempts, C1: 10 of 15 (BUG-001 and BUG-002), C2: 15 of 15) has nothing to explain.

## 3. Thinking-token reconciliation
- Stored: the ledger has, per request, `input_tokens`, `output_tokens`, `thinking_tokens`, cost, price-time fields. It does **not** store `promptTokenCount / candidatesTokenCount / thoughtsTokenCount / totalTokenCount`, nor the raw usage object. The OpenAI-compatible response carries `prompt_tokens`, `completion_tokens`, `total_tokens` and `completion_tokens_details.reasoning_tokens`; the adapter keeps them in `usage.raw` only inside the live response and then discards them.
- The adapter bills `output = max(completion_tokens, total_tokens - prompt_tokens)` and then **sets `reasoning_tokens` to 0**, so `thinking_tokens = 0` in all 45 records is an artifact of normalisation, not a measurement. The requested check (total - prompt - candidates > 0) is **not computable** for the 45 requests.
- What can be checked: for all 46 ledger reconcile rows, `cost_usd = (input x 0.75 + (output + thinking) x 3.75) / 1e6` holds to 1e-9, none is flagged `usage_estimated`. The one smoke call showed `total_tokens = prompt + completion` and `reasoning_tokens = 0`.
- If thoughts were included in the endpoint's `total_tokens`, the ledger already counts them inside `output_tokens` and cost is complete. If the endpoint omits thoughts from `total_tokens`, they were dropped. The size cannot be measured; under the reservation's own assumption (1,024 thinking tokens per request, output price $3.75 per 1M, 93.0431), the maximum extra for 45 requests is INR 16.08, giving a range of **INR 37.38 to 53.46**. This is an assumption-based bound, not a measurement, and the model could in principle think more than the reserve.
- Cheapest settlement: read the project's total billed cost or token usage for 2026-12-20 on the AI Studio usage/billing page and compare with ledger INR 37.38 (45 requests, 420,140 input and 23,110 output tokens plus the smoke call, 8 and 1).
- **Needs approval:** persist counts-only raw usage per request. Smallest additive change: an extra ledger field (or a separate counts-only sidecar file) written by the proxy from `usage.raw` (prompt, completion, reasoning, total). It touches sealed files (`engine/budget/upstreams.py`, `proxy.py` and/or the ledger) and therefore needs a v5 freeze; nothing was edited.

## Honest wording for the paper
> In a primary study of 45 single-shot repair attempts with one hosted model on three seeded bugs in one application, 44 were accepted by held-out tests (C0 15/15, C1 14/14, C2 15/15; one attempt was lost to an infrastructure failure). All attempts on a given bug produced the byte-identical patch regardless of arm, and for two of the three bugs that patch is identical to the reference fix. The task was therefore at ceiling, and the study provides no evidence for or against the value of ReplaySmith evidence. In addition, the benchmark source visible to the agent contained benchmark annotations and the corrected branch for BUG-001, so BUG-001 results are not valid evidence of repair ability. Cost was INR 37.38 by our ledger; provider-side thinking tokens were not stored separately, so that figure is a lower bound until reconciled with the provider's billing page.

## Limitations of this audit
Patch contents and prompts are not stored; the baseline hash is not recorded; the model's actual view of the annotated lines is inferred from the file list and input size; BUG-003's message greppability and the exact BUG-001 patch were not established; the per-minute rate limits of the model were never published, so no throttling analysis was possible.
