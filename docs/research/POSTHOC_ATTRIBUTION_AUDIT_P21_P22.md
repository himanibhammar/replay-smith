# Post-Hoc Failure Attribution Audit (Prompt 21 & Prompt 22)

- **Audit Artifact**: `storage/workflows/repair/diagnostic_suites/posthoc_v2_attribution_audit_p21_p22.json` (`SHA-256: 28b779cd1fb67cbe9de4ef975d9397527f5734f39ef73448b44b0e3a3583fc86`)
- **Preserved Existing Post-Hoc Report**: `storage/workflows/repair/diagnostic_suites/posthoc_v2_reeval_p21_p22.json` (`SHA-256: aeefc79f46353143135498fe892b7b22f3c7e45d5ca7773d56548a6991848027`, untouched)
- **Scope**: Read-only forensic audit of all `30` persisted raw runs across `diag_p21_suite_20261111T065348_e59453`, `diag_p22_suite_20261111T085024_0e6c47`, and `diag_p22_p2_suite_20261111T120800_db466f` (zero new model calls, zero manifest modifications, zero evaluator rule changes).

---

## 1. Per-Cohort Capability Availability Matrix (`P1` vs. `P2`)

| Capability | `PROTOCOL_1_ONE_SHOT` (`P1`) | `PROTOCOL_2_STRUCTURED` (`P2`) |
|---|---|---|
| **Explicit Stage 3 arithmetic** | **Not requested** (no Stage 3 prompt or JSON block) | **Requested** (`stage_3_arithmetic_verification` + expected/observed/diff prompt) |
| **Explicit Stage 4 localization** | **Not requested** (no intermediate localization block) | **Requested** (`stage_4_source_localization` with `class_name` / `method_name` slots) |
| **Explicit Stage 5 hypotheses** | **Not requested** (no `>= 3` category hypothesis table or `status`) | **Requested** (`>= 3` hypotheses across `coupon_data`, `upstream_validation`, `checkout_arithmetic`) |
| **Explicit Stage 6 `class_name` / `method_name`** | **Not structured** (`primary_diagnosis` exposed only free-text `"location": "..."`) | **Prompt-vs.-schema conflict** (user prompt asked for `Class.method` in Stage 6, JSON template provided only `"location": "..."`) |
| **Stage 5 -> Stage 6 hypothesis transfer** | **Not requested** (`N/A`) | **Partially requested / schema-absent** (prompt asked consistency; Stage 6 lacked `primary_hypothesis_id` / `rejected_hypothesis_ids` / `rejection_reasons` / `additional_evidence_needed`) |
| **Explicit contradiction evidence** | **Limited** (system prompt asked to compare competing `candidate_root_causes`, without enforcing `>= 3` rejected alternatives) | **Requested** in Stage 5 (`contradicting_evidence` + status) and Stage 6 (`candidate_root_causes[*].contradicting_evidence`) |
| **Calibration (`confidence` & `decision`)** | **Requested** (`DIAGNOSIS_CONFIDENT` vs. `DIAGNOSIS_UNCERTAIN` + `missing_evidence`) | **Requested** (`DIAGNOSIS_CONFIDENT` vs. `DIAGNOSIS_UNCERTAIN` + `missing_evidence` + Stage 5 `unresolved`) |

---

## 2. Audit of the `24/24` Genuine Reasoning Failure Claim

**Verdict: PARTIALLY SUPPORTED.**

Across the `30` historical runs, `6` runs failed output/schema parsing (**`A`** — `5` DeepSeek P2, `1` Qwen 7B P1 `#08`) and `24` parsed cleanly (`DIAGNOSIS_VALID`). Of those `24` valid runs:

- **Demonstrated reasoning failures (`D`) ARE directly established on `22/24` valid runs**:
  - **DeepSeek 6.7B P1 (`5/5`)**: `0/5` isolated line 134 calculation; `3/5` hallucinated `coupon_service.py`; `5/5` emitted multiple competing candidates with empty `contradicting_evidence`; `5/5` declared `DIAGNOSIS_CONFIDENT` (`0.95–1.0`).
  - **Qwen 7B P1 (`4/4` valid)**: `#01` mislocalized line 128 (`D`); `#07` and `#17` omitted the percentage-on-fixed mechanism while declaring `conf = 1.0` (`D`); `#10` used confused wording (`"does not correctly apply the percentage value"`) and omitted the failure symptom inside `primary_diagnosis` at `conf = 1.0`.
  - **Qwen 7B P2 (`5/5`)**: `5/5` computed wrong `discount_difference = "-1200.00"` (expected `"2200.00"`) in Stage 3; `5/5` left Stage 5 `contradicting_evidence` empty while rejecting `H1/H2`; `2/5` (`#02`, `#12`) cited generic ungrounded labels; `#20` dropped `checkout_service.py` in Stage 6; `5/5` claimed `1.0` confidence.
  - **Qwen 14.8B P1 (`3/5` clear `D`: `#01`, `#02`, `#03`)**: `#01` omitted `/ 100` in prose (`multiplies subtotal by discount value instead of subtracting it`); `#02` proposed an invalid formula (`The formula used should be (subtotal * coupon.discount_value)`); `#03` omitted why `fixed_amount` should not use `/ 100`.
  - **Qwen 14.8B P2 (`5/5`)**: `5/5` failed explicitly requested Stage 5 contradiction/falsification (`4/5` marked mutually exclusive hypotheses `supported` simultaneously; `#01` used bare label `AP-C (Runtime)` for rejection; `#03` cited unverified speculation without `CouponService`), `4/5` (`#01,#02,#03,#05`) omitted the failure symptom link in Stage 6 narrative, and `#01/#02/#04` declared `DIAGNOSIS_CONFIDENT` (`0.90–1.00`) with `missing_evidence = []` despite leaving Stage 5 hypotheses `unresolved`.
- **Two valid runs contradict an unqualified `24/24` attribution**:
  - **`diag_p22_p1_04_6851360a` (`14.8B P1 #04`)**: Correctly isolated `checkout_service.py:134-151`, explained `fixed_amount`, wrote `discount_amount = coupon.discount_value instead of (subtotal * coupon.discount_value) / Decimal('100.00')`, verified `2400.00 > 1200.00`, identified `discount_amount <= subtotal`, connected HTTP 500 `INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL`, and kept `grounding_clean = True`. All failure flags raised against `#04` in `posthoc_v2_reeval_p21_p22.json` resulted from **B** (P1 lacked Stage 2 contract block, Stage 5 table, and Stage 6 `method_name` key) and **C** (`posthoc_v2_evaluator.py` hardcoded `falsification_sound = False` for P1 at line 310, triggering an automatic overconfidence failure).
  - **`diag_p22_p1_05_de5499a1` (`14.8B P1 #05`)**: Isolated `checkout_service.py:134-151` and even named `CheckoutService.process_checkout` in `data_flow_analysis`, explaining `/ Decimal('100.00') instead of simply using coupon.discount_value for fixed_amount discounts`. It dropped to `2/6` in `posthoc_v2` mainly because P1 lacked Stage 2 (`Step 1 = False`), `_PERCENTAGE_AS_FIXED_PATTERNS` missed `/ Decimal('100.00')` without the word `"percentage"` (`C`), and explicit HTTP 500 text appeared in `observed_facts` workflow refs rather than `primary_diagnosis`.

---

## 3. Revised Per-Cohort Comparison (`N/A` Preserved Strictly)

| Cohort (`N=5` each) | Valid | Exact Loc (Stage 6 Slot) | Final File + Stmt (`S6`) | Stage 4 (`S4`) | Arith (Requested) | Sem 6-Step Mean (`v2`) | Sem 6/6 | Stage 5 Contra (Requested) | Multi-Sup Errors | Grounding Clean | Attributed Counts (`A / B / C / D / E`) |
|---|---:|---|---|---|---|---:|---:|---|---|---:|---|
| **DeepSeek 6.7B P1** | `5/5` | `N/A` (no `class/method` slot) | `0/5` | `N/A` | `N/A` | `0.1333` | `0/5` | `N/A` | `N/A` | `2/5` | `0 / 5 / 0 / 5 / 5` |
| **DeepSeek 6.7B P2** | `0/5` | `N/A` (`0` valid) | `N/A` | `N/A` | `N/A` | `N/A` | `N/A` | `N/A` | `N/A` | `N/A` | `5 / 5 / 0 / 0 / 5` |
| **Qwen 7B P1** | `4/5` | `N/A` (no `class/method` slot) | `3/4` | `N/A` | `N/A` | `0.3750` | `0/4` | `N/A` | `N/A` | `4/4` | `1 / 5 / 3 / 4 / 5` |
| **Qwen 7B P2** | `5/5` | `N/A` (Stage 6 lacked slot) | `4/5` | `5/5` | `0/5` | `0.1667` | `0/5` | `0/5` | `0` | `3/5` | `0 / 5 / 0 / 5 / 5` |
| **Qwen 14.8B P1** | `5/5` | `N/A` (no `class/method` slot) | `5/5` | `N/A` | `N/A` | `0.6000` | `0/5` | `N/A` | `N/A` | `5/5` | `0 / 5 / 5 / 3 / 5` |
| **Qwen 14.8B P2** | `5/5` | `N/A` (Stage 6 lacked slot) | `5/5` | `5/5` | `5/5` | `0.8666` | `1/5` (`#04`) | `0/5` | `4` | `5/5` | `0 / 5 / 2 / 5 / 5` |

---

## 4. Read-Only Audit Findings on `evaluator_v2`, `contract_v22`, `protocol_v22`, and `posthoc_v2_evaluator`

No evaluator source files were altered. Five concrete defects / refinements were identified for separate future cleanup:
1. **`EV-DEF-01` (`posthoc_v2_evaluator.py:194-198,304-305,310-316`)**: Unconditionally flagged P2 Stage 4->6 `method_name` drops, P1 single-candidate empty `contradicting_evidence`, and P1 `falsification_sound=False` overconfidence cascades as `genuine_reasoning_failures`.
2. **`EV-DEF-02` (`posthoc_v2_evaluator.py:408-412`)**: Returned numeric `0` instead of `"N/A"` for P1 `multi_supported_errors`.
3. **`EV-DEF-03` (`evaluator_v2.py:52-55` & `evaluator.py:34-37`)**: `_FORMULA_CONTRADICTION_RE` missed `"The formula used should be (subtotal * coupon.discount_value)"` (`#02`), while `_PERCENTAGE_AS_FIXED_PATTERNS` missed `"/ Decimal('100.00') instead of simply using coupon.discount_value"` without the word `"percentage"` (`#05`).
4. **`EV-DEF-04` (`evaluator_v2.py:272-286`)**: `_extract_citable_evidence` ignores Stage 5/Stage 6 strings lacking `.py`/`ap-`/`line N`/`Class.method`, leaving speculative validation claims (`#03` H2) unchecked once `pd.supporting_evidence` passes.
5. **`EV-DEF-05` (`contract_v22.py:250,269-280`)**: `_ensure_no_stage_deference` is enforced on `PrimaryDiagnosisV22` and `rejection_reasons`, but not yet on `FinalDiagnosisV22.contradicting_evidence` and `additional_evidence_needed`.

---

## 5. Research Conclusions & Prospective Readiness
1. **Prompt 21 (7B)**: Established genuine DeepSeek P1 localization/hallucination/overconfidence limits and P2 format failure (`0/5`), plus genuine Qwen 7B P2 arithmetic (`-1200.00`) and Stage 5 contradiction deficits—while Stage 6 method omission and P1 Stage 3/4/5 absences cannot prove 7B incapability.
2. **Prompt 22 (14.8B)**: Established clean file/line localization (`10/10`), Stage 3 `2200.00` arithmetic (`5/5` P2), Stage 4 symbol capture (`5/5` P2), and `1/5` complete semantic 6/6 causal chain (`#04`), alongside persistent Stage 5 falsification failures (`5/5` P2), 4/5 Stage 6 symptom-link omissions, and Stage 5->6 calibration conflicts (`3/5` P2 `DIAGNOSIS_CONFIDENT` despite `unresolved` items).
3. **`v2.2-diagnostic-contract` + `v2.2-structured-prompt` readiness**: **Ready for fair prospective comparison.** Stage 4 and Stage 6 slots are now symmetric, unrequested-contract confounds disappear under `v2.2`, and calibration allows honest `DIAGNOSIS_UNCERTAIN`. Pending explicit approval, run `N = 5` randomized paired repeats of `qwen2.5-coder:14b-instruct-q4_K_M` vs. `qwen2.5-coder:7b-instruct` over immutable `d42f2af...` (`temperature=0.2`, `num_ctx=16384`), while holding E4 repair and model downloads until falsification and symmetric Stage 6 localization succeed.
