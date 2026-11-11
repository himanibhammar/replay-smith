# Prompt 25: Prospective Evaluator Hardening & Controlled Benchmark Readiness

- **Readiness Artifact (JSON)**: [`prompt25_prospective_readiness_v22.json`](file:///d:/data/vs%20code/replay-smith/storage/workflows/repair/diagnostic_suites/prompt25_prospective_readiness_v22.json) (`SHA-256: 543d74c24f285bc1181484a6662943b27733a4c42954731c31efb6f393306aaf`)
- **Verdict**: **`READY_WITH_LIMITATIONS`** (Prospective `v2.2` framework is ready for controlled paired evaluation of `qwen2.5-coder:7b-instruct` vs. `qwen2.5-coder:14b-instruct-q4_K_M` upon explicit approval, subject to documented reproducibility and single-benchmark bounds below.)
- **Commits**: `1f6516d` (Layer A/B split, Stage 4/6 symmetry, `EV-DEF-03`/`04`/`05`), `c574ff3` (`EV-DEF-01`/`02`, `DiagnosticV22Runner`, `test_p25_01`–`test_p25_15`), plus documentation commit (this file).
- **Gate Compliance**: Zero live model calls, zero model downloads, zero E4 runs, zero candidate patches generated, and zero modifications to historical P18–P24 files or evaluators.

---

## 1. Historical Preservation & Baseline Verification

All historical Prompt 18–24 artifacts and Prompt 24 baseline (`efea6d498821a7df6712f95205d3da40f731d366`) remain byte-identical:

| Artifact | Verified Path | SHA-256 Digest |
|---|---|---|
| Canonical BUG-001 source | [`checkout_service.py`](file:///d:/data/vs%20code/replay-smith/demo-shop/src/demo_shop/services/checkout_service.py) | `8c32eda938ae1f2c1588d351a2b4e2042267c6f93ee09e06726031e7b04c76ee` |
| Canonical BUG-001 regression test | [`test_regression_4e25e5bb..._synth_a19f00f2eb.py`](file:///d:/data/vs%20code/replay-smith/storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py) | `f0a0cd6c808aa839604edb394ca9096bfd90d6970dfd6d090a1c133984776f67` |
| Frozen Prompt 20 manifest / `CONDITION_A_PLUS_V2` | [`diag_condition_a_plus_v2_01_a3562807.json`](file:///d:/data/vs%20code/replay-smith/storage/workflows/repair/diagnostic_experiments/diag_condition_a_plus_v2_01_a3562807.json) | Manifest: `76d3aa5ea103eb2a41b29c289d6cd13195a2d29c4de3b75ea6c428ac91318f94`<br>Context: `d42f2af48cb7fdd5179b44be4a4c6c0074decef0839f56e67f783f093e7ae6b6` (`3,863` est. tokens) |
| Historical P21/P22 post-hoc report (Prompt 23) | [`posthoc_v2_reeval_p21_p22.json`](file:///d:/data/vs%20code/replay-smith/storage/workflows/repair/diagnostic_suites/posthoc_v2_reeval_p21_p22.json) | `aeefc79f46353143135498fe892b7b22f3c7e45d5ca7773d56548a6991848027` |
| Prompt 24 failure attribution audit JSON | [`posthoc_v2_attribution_audit_p21_p22.json`](file:///d:/data/vs%20code/replay-smith/storage/workflows/repair/diagnostic_suites/posthoc_v2_attribution_audit_p21_p22.json) | `28b779cd1fb67cbe9de4ef975d9397527f5734f39ef73448b44b0e3a3583fc86` |
| P18–P22 historical suites | `diag_suite_20261110T155155_6a09ee.json` … `diag_p22_p2_suite_20261111T120800_db466f.json` | All 6 SHA-256 digests unchanged (`aa52c6ae...`, `3dd497ff...`, `ea328588...`, `68d30e56...`, `3ac9cfbc...`, `e5613dd6...`) |

---

## 2. Prospective `v2.2` Pipeline Audit & Contract Symmetry

The prospective path connects five versioned components cleanly:

1. **Prompt Builder ([`protocol_v22.py`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/protocol_v22.py))**: [`build_v22_protocol_prompts`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/protocol_v22.py) (`V22_PROMPT_VERSION = "v2.2-structured-prompt"`) embeds unmodified frozen Prompt 20 context (`context_sha256 = d42f2af48cb7fdd5179b44be4a4c6c0074decef0839f56e67f783f093e7ae6b6`, `context_bytes_identical = True`), producing updated prompt digests after Stage 4/6 JSON template alignment:
   - `system_prompt_sha256`: `2cea937e2f54d7914f68b4fc99ecff28f64497fe68a01e8f02065dd57e33d48d`
   - `user_prompt_sha256`: `707d854714dde5f52cd49432a8b07e5cc11d259f9a412202944155e079b29bcf`
   - `combined_prompt_sha256`: `1f982c5f0556fddb8df3237b120735d4899212abb226bea7b86db72096a9c46c`
   - `estimated_total_tokens`: `1759` (`len(combined.split())`, corresponding to `18,914` combined characters; [`verify_no_ground_truth_leak`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/context_builder.py) and [`verify_a_plus_exclusions`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/context_builder.py) both pass).
2. **Contract Schema ([`contract_v22.py`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/contract_v22.py))**:
   - **Symmetric Stage 4 <-> Stage 6 Localization**: Both [`Stage4SourceLocalizationV22`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/contract_v22.py) and [`PrimaryDiagnosisV22`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/contract_v22.py) enforce the same structured localization slots (`file_path`, `class_name`, `method_name`, integer `line_start`/`line_end`, `defective_statement`, `mechanism`, `supporting_evidence`), serialized explicitly in both Stage 4 and Stage 6 of the `v2.2` prompt JSON template (`Stage 4` adds `calculation_vs_guard_distinction`; `PrimaryDiagnosisV22` adds `explanation`). Zero Stage 4 -> Stage 6 backfill occurs.
   - **Stage 5 <-> Stage 6 Falsification Alignment**: [`FinalDiagnosisV22`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/contract_v22.py) enforces `primary_hypothesis_id`, optional `compatible_hypothesis_ids` + `compatibility_rationale` (permitting genuinely compatible multi-cause hypotheses with explicit rationale while rejecting concurrent mutually exclusive `supported` hypotheses), `rejected_hypothesis_ids`, `rejection_reasons`, `unresolved_hypothesis_ids`, and `additional_evidence_needed`.
3. **Layer A Generic Contract Validator ([`generic_evaluator.py`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/generic_evaluator.py))**: Runs oracle-free validation without BUG-001 fixtures or constants.
4. **Layer B Benchmark-Specific Oracle ([`evaluator_v2.py`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/evaluator_v2.py))**: Composes Layer A, then applies DemoShop BUG-001 checks.
5. **Prospective Paired Runner ([`runner_v22.py`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/runner_v22.py))**: Executes canonical tamper checks, persists immutable manifests (`DiagnosticV22Manifest`), and computes `N/A`-safe suite metrics (`DiagnosticV22SuiteSummary`).

---

## 3. Resolution of Prompt 24 Defects (`EV-DEF-01` – `EV-DEF-05`)

| Defect | Root Cause (Prompt 24) | Prospective / Attribution Fix | Verification Tests |
|---|---|---|---|
| **`EV-DEF-01`** | Unrequested P1 capabilities & P2 legacy schema omissions were counted under `genuine_reasoning_failures`, and P1 triggered hardcoded `falsification_sound=False` calibration penalties. | [`posthoc_v2_evaluator.py`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/posthoc_v2_evaluator.py) records unrequested P1 Stage 2–6 capabilities as `N/A` / `not_assessable_capabilities`, assigns P2 Stage 4->6 `method_name` drops to `schema_failures` (`location` slot asymmetry), and evaluates P1 calibration without falsification penalties. | [`test_p25_01`](file:///d:/data/vs%20code/replay-smith/apps/backend/tests/test_prospective_v22_pipeline.py), `test_p25_02`, [`test_posthoc_reevaluation_no_backfill_and_four_way_failure_attribution`](file:///d:/data/vs%20code/replay-smith/apps/backend/tests/test_v22_prompt_and_posthoc.py) |
| **`EV-DEF-02`** | `multi_supported_errors` emitted numeric `0` instead of `"N/A"` for P1, and denominator logic risked including `N/A` runs. | `posthoc_v2_evaluator.py` returns `"N/A"` on P1 `multi_supported_errors`; `aggregate_boolean_metric_with_na` and `aggregate_float_metric_with_na` strictly exclude `None`/`N/A` from cohort denominators (`runner_v22.py` & `posthoc_v2_evaluator.py`). | `test_p25_01`, `test_p25_15` |
| **`EV-DEF-03`** | `_FORMULA_CONTRADICTION_RE` and arithmetic percentage checks missed `Decimal('100.00')` (`14B P1 #05`), comma-formatted decimals, and valid `200 / 100` multi-step scaling while rejecting bogus formulas needed tighter guards. | [`evaluator_v2.py`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/evaluator_v2.py) introduces `_verifies_bug001_percentage_operation` and tightens `_DIVIDE_BY_100_VS_DIRECT_RE` + `_FORMULA_CONTRADICTION_RE` (`(subtotal * coupon.discount_value)` without `/ 100` still fails; valid comma/two-step/`Decimal(...)` scaling passes). | `test_p25_03`, `test_p25_04`, [`test_05`](file:///d:/data/vs%20code/replay-smith/apps/backend/tests/test_diagnostic_evaluator_v2.py) |
| **`EV-DEF-04`** | Stage 5/Stage 6 evidence strings lacking `.py` / `line N` / `Class.method` could smuggle speculative claims unchecked. | [`verify_evidence_item_provenance`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/generic_evaluator.py) in Layer A audits every hypothesis `supporting_evidence` / `contradicting_evidence` entry against `context_text`, `supplied_symbols`, and workflow observations; ungrounded/vague/speculative items are flagged in `invented_references` / `unsupported_claims`. | `test_p25_05`, `test_p25_06`, `test_11` |
| **`EV-DEF-05`** | Stage deference placeholders (`"see Stage 4"`, `"same as Stage 5"`) were blocked on `PrimaryDiagnosisV22` and `rejection_reasons` but omitted on `FinalDiagnosisV22.contradicting_evidence` and `additional_evidence_needed`. | `contract_v22.py` applies deference and forbidden-patch validators across Stage 4, `PrimaryDiagnosisV22`, `rejection_reasons`, `FinalDiagnosisV22.contradicting_evidence`, and `FinalDiagnosisV22.additional_evidence_needed`. | `test_p25_07`, `test_13` |

---

## 4. Layer A (Generic) vs. Layer B (Benchmark-Specific) Separation

| Layer | Class & Module | Evaluation Scope & Constants | Responsibilities |
|---|---|---|---|
| **Layer A** | [`GenericContractEvaluator`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/generic_evaluator.py) (`v2.2-generic-contract-validator`) | `evaluation_layer = "LAYER_A_GENERIC_CONTRACT_VALIDATION"`, `oracle_free = True`. **Zero imports or constants from DemoShop BUG-001** (AST- and token-verified in `test_p25_13`). | Required Stage 1–6 completeness; Stage 4 <-> Stage 6 coordinate consistency; domain-agnostic `Decimal` arithmetic consistency (`difference = |expected - observed|`, sign & `exceeds` check); provenance audit; compatible vs. mutually exclusive Stage 5/6 falsification checks; quality-vs-confidence calibration. |
| **Layer B** | [`DiagnosticEvaluatorV2`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/evaluator_v2.py) (`diagnostic-evaluator-v2`) | `benchmark_id = "demoshop-bug001"`, `evaluation_scope = "BENCHMARK_SPECIFIC_DEMOSHOP_BUG001"`, **`generic_capability_claim_permitted = False`**. | Invokes Layer A first, then evaluates DemoShop BUG-001 ground-truth localization (`checkout_service.py`, `CheckoutService.process_checkout`, lines `128–134` / `134`), `1200`/`200`/`2400`/`2200` arithmetic, semantic 6-step causal chain + anti-keyword-stuffing guards, and BUG-001-specific unsupported claim checks. |

---

## 5. Reproducibility Spec & Documented Limitations

[`ReproducibilitySpecV22`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/runner_v22.py) records exact configuration before execution:

- **Paired Cohort Plan**: `qwen2.5-coder:7b-instruct` (digest `dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364`, `7.6B`, `Q4_K_M`) vs. `qwen2.5-coder:14b-instruct-q4_K_M` (`9ec8897f747e938a7c73906e060461598431b5d4713163bd75ff78bb4a8d9675`, `14.8B`, `Q4_K_M`), `repeats_per_model = 5`, `randomization_strategy = "seeded_interleaved_shuffle_via_random_Random"`, `schedule_seed = 20261125`.
- **Decoding Parameters**: `temperature = 0.2`, `context_window = 16384`, `max_output_tokens = 2048`, `repeat_penalty = 1.15`, `response_format = "json"`, `timeout_seconds = 600.0`.
- **Failure & Raw-Output Policies**: Raw model output and `output_sha256` persist unconditionally prior to evaluation; `INFRASTRUCTURE_FAILURE` is excluded from parse denominators; `INVALID_OUTPUT` is attributed as `A_MODEL_OUTPUT_FAILURE` with downstream metrics kept `N/A`.

### Explicit Non-Blocking Limitations (`READY_WITH_LIMITATIONS`)

1. **`LIM-01` (Inference Seed Forwarding in `OllamaClient`)**: [`OllamaClient.generate`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/provider/ollama_client.py) passes `temperature`, `num_ctx`, `num_predict`, `format="json"`, and hardcoded `repeat_penalty=1.15` to Ollama `/api/chat`, but does **not** transmit an inference `seed` option (`ollama_chat_seed_sent = False` in `ReproducibilitySpecV22`). Run scheduling order is deterministically seeded (`20261125`), while decoding at `temperature=0.2` remains stochastic unless `OllamaClient` is separately updated under approval.
2. **`LIM-02` (`WorkflowArtifactStore` Legacy Loaders)**: [`WorkflowArtifactStore.save_diagnostic_experiment_manifest`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/ingestion/storage/artifact_store.py) and `save_diagnostic_suite_summary` store v2.2 manifests cleanly, whereas legacy `load_diagnostic_experiment_manifest` / `load_diagnostic_suite_summary` (`artifact_store.py:956, 1012`) still validate against Prompt 18–20 Pydantic classes (left untouched for historical compatibility; v2.2 artifacts deserialize via `DiagnosticV22Manifest.model_validate_json` and `DiagnosticV22SuiteSummary.model_validate_json`).
3. **`LIM-03` (Single-Benchmark External Validity)**: Evaluation targets one Python/FastAPI defect (`demoshop-bug001`) at `N=5` per model, and Stage 2/3 JSON field names in `v2.2-diagnostic-contract` retain domain-originated identifiers even though Layer A validates them domain-agnostically. Layer B blocks generic coding-capability claims via `generic_capability_claim_permitted = False`.
4. **`LIM-04` (14B Split Offload Runtime)**: At `num_ctx=16384` on 8 GiB VRAM, `qwen2.5-coder:14b-instruct-q4_K_M` historically executed at ~49% GPU / ~51% CPU (`~374s/call` under P2). Current `max_output_tokens=2048` and `timeout_seconds=600.0` are retained unless prospective execution reveals truncation or timeout.

---

## 6. Deterministic Verification Summary (Commit `c574ff3`)

All offline deterministic suites passed prior to adding this documentation commit (re-verified post-commit as well):

- Targeted `v2.2` + diagnostic regression suites (`test_diagnostic_evaluator_v2.py` [16], `test_v22_prompt_and_posthoc.py` [3], `test_prospective_v22_pipeline.py` [15], `test_repair_diagnostic.py` [16]): **`50 passed in 1.66s`**
- Localization benchmark isolation test (`test_localization_demoshop_benchmark.py`): **`1 passed in 16.70s`**
- Full backend suite (`apps/backend/tests`): **`377 passed, 2 skipped in 544.43s`** (`test_repair_agent_demoshop_live.py:46` and `test_repair_live_multi_model.py:16` skipped for absent `REPAIR_LLM_API_KEY`/`OPENAI_API_KEY`/`GEMINI_API_KEY`)
- DemoShop application suite (`demo-shop/tests`): **`42 passed in 42.55s`**

In-memory post-hoc check across immutable P21/P22 suites confirms `EV-DEF-01`/`EV-DEF-02`/`EV-DEF-03` resolution cleanly (e.g., `14B P1` genuine-failure run count shifts `5 -> 2`, `semantic_6step_mean` updates `0.600 -> 0.700`, and P1 `multi_supported_errors` outputs `"N/A"` cleanly) with **zero writes** to historical artifacts.

---

## 7. Approval Gate

Prospective execution remains stopped here pending explicit user authorization to run `DiagnosticV22Runner.run_suite(...)` (`qwen2.5-coder:7b-instruct` vs. `qwen2.5-coder:14b-instruct-q4_K_M`, 5 paired repeats each on immutable `CONDITION_A_PLUS_V2`, `N = 10` total calls; zero model downloads, zero E4 repair).
