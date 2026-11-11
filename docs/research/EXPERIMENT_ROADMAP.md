# ReplaySmith: Experimental Evaluation Roadmap

**Document ID:** RES-004  
**Status:** Experimental Design Specification  
**Current Phase:** Phase 1 Foundation & Evaluation Planning  

---

## 1. Experimental Methodology Overview

To establish the scientific validity of ReplaySmith, the platform will undergo an empirical evaluation designed to answer Research Questions RQ1 through RQ8. The evaluation combines synthetic benchmarks, open-source web applications with known defects, real-world HAR recordings, and controlled developer comprehension studies.

> [!IMPORTANT]
> In accordance with research integrity standards, all experimental figures, runtimes, and statistical comparisons presented during development are targets and hypotheses. Actual empirical measurements will be gathered and published during Phase 11.

---

## 2. Baseline Algorithms for Comparison

ReplaySmith (specifically the ReplayDD algorithm) will be benchmarked against five representative baseline techniques:

| Baseline | Description | Adaptation for API Workflows |
|---|---|---|
| **Classical `ddmin`** | Zeller's 2002 divide-and-conquer delta debugging. | Augmented with dynamic rebinding to enable baseline execution of sub-sequences. |
| **ProbDD** | Probabilistic delta debugging using removal probability scores. | Augmented with dynamic rebinding; evaluates batch partitioning strategies. |
| **CDD** | Counter-based Delta Debugging tracking item failures. | Augmented with dynamic rebinding. |
| **REST Shrinker** | Property-based shrinker inspired by QuickCheck and RESTler. | Traverses declared OpenAPI schemas to remove independent endpoints. |
| **LLM-Only Reducer** | Large Language Model (e.g., Claude 3.5 Sonnet / GPT-4o) prompted with the raw trace. | Tasked with directly predicting the minimal failing request sequence without replay feedback. |

---

## 3. Benchmark Datasets and Testbeds

The evaluation uses a multi-tier benchmark suite:

```
+─────────────────────────────────────────────────────────────────────────────+
|                         BENCHMARK SUITE STRUCTURE                           |
+─────────────────────────────────────────────────────────────────────────────+
  Tier 1: Synthetic Trace Generator (Parameterized scale: 10 - 500 requests)
  Tier 2: Reference FastAPI Application (Ground-truth bugs, seeded database)
  Tier 3: Open-Source Target Applications (Real-world REST architectures)
  Tier 4: Sanitized Real-World Production HAR Files (Complex multi-origin traffic)
+─────────────────────────────────────────────────────────────────────────────+
```

### Tier 1: Synthetic Trace Generator
- **Purpose**: Measure scalability, algorithmic complexity, and asymptotic behavior under controlled conditions.
- **Parameters**:
  - Workflow length: 10, 25, 50, 100, 250, 500 requests.
  - Noise ratio: 50% to 95% removable non-critical requests.
  - Dependency density: Sparse ($O(N)$ edges) to dense ($O(N^2)$ edges).
  - Volatile token churn: 1 to 20 unique dynamic variables per step.
  - Hidden database state depth: 1 to 5 intermediate state-writing operations.

### Tier 2: Reference FastAPI E-Commerce Application
- **Purpose**: Establish ground truth for functional correctness, Necessity Map categorization, and code repair.
- **Domain**: Modern e-commerce shop featuring authentication, carts, inventory, coupon calculations, and checkout billing.
- **Defect Catalog**: 12 seeded ground-truth defects spanning:
  - Calculation errors (e.g., discount rounding bugs).
  - State race conditions (e.g., duplicate order submission).
  - Authentication edge cases (e.g., token expiration on checkout).
  - Null-pointer and type-conversion runtime crashes (HTTP 500).

### Tier 3: Open-Source Applications
- Selected open-source web services (e.g., Conduit RealWorld backend, Saleor, open-source microservices) with documented historical issues.

### Tier 4: Sanitized Real-World HAR Files
- A collection of sanitized, anonymized HAR traces donated from development and QA teams, representing real-world noise, third-party analytics, and asset requests.

---

## 4. Ablation Study Matrix

To isolate the contribution of individual ReplayDD architectural components (addressing RQ4), the following ablation configurations will be executed across all Tier 1 and Tier 2 benchmarks:

| Model Variant | Rebinding | Slicing | Priority Heuristics | Invalid Learning | DB Tracing | Snapshots |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| **Full ReplayDD** | Yes | Yes | Yes | Yes | Yes | Yes |
| **Ablation $A_1$ (No Rebind)** | No | Yes | Yes | Yes | Yes | Yes |
| **Ablation $A_2$ (No Slicing)** | Yes | No | Yes | Yes | Yes | Yes |
| **Ablation $A_3$ (No Priority)**| Yes | Yes | No | Yes | Yes | Yes |
| **Ablation $A_4$ (No Learning)**| Yes | Yes | Yes | No | Yes | Yes |
| **Ablation $A_5$ (No DB Trace)**| Yes | Yes | Yes | Yes | No | Yes |
| **Ablation $A_6$ (No Snapshots)**| Yes | Yes | Yes | Yes | Yes | No |

---

## 5. Quantitative Evaluation Metrics

1. **Reduction Ratio**:
   $$\text{RR} = \frac{|W| - |W'|}{|W|} \times 100\%$$
2. **Replay Count Efficiency**: Total number of reset-and-replay executions required to reach termination.
3. **Wall-Clock Elapsed Time**: Total time (seconds) to achieve verified 1-minimality.
4. **Preservation Accuracy**: Percentage of minimization runs where the terminal failure signature exactly matches the baseline failure signature.
5. **Failure Slippage Rate**: Percentage of runs where minimization converged on a different, unintended failure.
6. **Necessity Categorization Precision & Recall**: Accuracy of Trigger vs. Setup labels evaluated against ground truth.
7. **Fault Localization EXAM Score & MRR**:
   - $\text{EXAM} = \frac{\text{Rank of First Defect Statement}}{\text{Total Executable Statements}} \times 100\%$
   - $\text{MRR} = \frac{1}{\text{Rank of First Defect Statement}}$
   - On DemoShop BUG-001: Rank 1 achieved ($\text{MRR} = 1.0000$, $\text{EXAM} = 1.89\%$ within business services module).
8. **Patch Validation Gate Rate**: Proportion of synthesized patches that clear all validation tiers (generated tests, original tests, build gates, repeated runs).
   - On DemoShop BUG-001 APR Benchmark (Mock-Provider Validated Repair): 100.0% patch application rate, 100.0% synthesized regression repair rate (with verified SHA-256 test hash stability), 100.0% existing test preservation rate (42/42 tests passing), and zero modifications to canonical working tree.
   - On Prompt 12 Autonomous LLM Repair Agent: Multi-iteration evidence-driven agent with tool sandboxing, Docker container isolation, repeated patch prevention, and failure reflection loop. Live LLM benchmark established (`test_repair_agent_demoshop_live.py`) with honest reporting of BLOCKED when provider credentials are not in environment.
   - On Prompt 13 Multi-Model Autonomous Repair Framework: Native Google Gemini integration (`google-genai` SDK) and local Qwen 2.5 Coder (`Ollama`) operating over a common provider interface. Standardized 4-tier experimental matrix (E1: one-shot baseline, E2: repository-aware, E3: iterative feedback, E4: full ReplaySmith methodology). 14 quantitative metrics tracked in reproducible JSON manifests. Probed live Gemini API and local Ollama server, reporting genuine status transparently. All 61 offline tests pass 100%.
   - On Prompt 14 First Real Autonomous Code Repair Experiment: First genuine, end-to-end autonomous program repair execution using local Ollama model `deepseek-coder:6.7b-instruct` on NVIDIA GeForce RTX 5060 Laptop GPU (`exp_e4_full_methodology_a211ebfc`). Full E4 methodology executed over 491.9 seconds, 42,839 tokens consumed across 5 complete iterative turns. Model successfully deduced ground-truth defect cause and formed valid repair plan, but exhibited unified diff context hallucination (mixing inventory checks from line 85 into line 134 context), causing Stage 1 diff application rejection. System reported `LIVE_REPAIR_FAILED` with zero fabrication, rejected all invalid code before execution, and preserved canonical artifacts with 100% hash stability.
   - On Prompt 15 Structured Source-Edit Protocol & DeepSeek Retry (`exp_e4_full_methodology_c81bc152`): Replaced model-authored unified diffs with schema-validated structured source edits (`replace_exact`, `insert_after_exact`, `delete_exact`), SHA-256 baseline snapshots, AST symbol anchors, and deterministic `difflib` materialization, while hardening Docker sandboxing (`--internal` Stage 3 network, `--network none` Stage 4 suite, `--read-only` rootfs, zero host fallback) and labeling self-review as `SAME_MODEL_REVIEW`. On the controlled retry (`ollama` / `deepseek-coder:6.7b-instruct`, `207.071s`, `16,126` tokens), the model emitted schema-valid JSON on both turns (removing the diff syntax hurdle), but mislocalized the fault to `coupon_service.py` with quoted symbol `"'CouponService.calculate_discount'"` and cross-file snippet confabulation. `SourceAnchorValidator` rejected both turns cleanly (`TARGET_SYMBOL_NOT_FOUND`), stopped early at turn 2, preserved canonical hashes, and classified the run `LIVE_REPAIR_FAILED`.
   - On Prompt 16 Context-Locked Source Repair & DeepSeek Experiment (`exp_e4_full_methodology_7229fc9b`, with CRLF diagnostic discovery `07f0e8e7`): Locked exact server-selected AST regions via `ImmutableTargetDescriptor` (`checkout_service.py:134-153`, `statement_block`), filtered distracting sibling branches and variant comments (`3,111` context tokens), and restricted model responses to `{reasoning, edit: replace_region | NO_CHANGE, additional_dependency_requests}` with strict indentation/AST/out-of-region validation. After fixing a CRLF vs LF text-hash mismatch in `validator.py` surfaced by `07f0e8e7`, `7229fc9b` (`218.45s`, `11,667` tokens, 2 turns) eliminated cross-file targeting and forbidden keys cleanly (`target_selection_success=true`, `model_reasoning_success=true`), but stalled at `OUT_OF_REGION_SCOPE_ESCAPE` because the 6.7B model emitted an unescaped multi-line string break at indentation 0 while copying the `HTTP 500` guard block rather than deriving the arithmetic fix (`LIVE_REPAIR_FAILED`).
   - On Prompt 17 Alternative Local Model Evaluation — Qwen2.5-Coder 7B (`exp_e4_full_methodology_98dd246f`): Pulled `qwen2.5-coder:7b-instruct` (`7.6B`, `Q4_K_M`, `4.7 GB`, digest `dae161e27b0e...`) with explicit user approval, verified exact Ollama model-tag identity matching and `100% GPU` execution (`5.5 GB` / `5933 MiB / 8151 MiB` VRAM), passed a non-DemoShop structured capability probe (`53.161s`, `1,373` tokens, `materialization_success=true`), and ran one controlled Context-Locked E4 experiment using the exact Prompt 16 descriptor (`tgt_3e63a99e66a6`) and context package hash (`6b60c9a7...`). Qwen completed Turn 1 in `9.844s` (`3,636` tokens) with schema-valid JSON, zero target-identity violations, and cleanly invoked `operation: "NO_CHANGE"` (hypothesizing upstream `CouponService.get_and_validate_coupon` validation rather than identifying the percentage division at line 134), preserving canonical hashes (`LIVE_REPAIR_FAILED`).
   - On Prompt 18 Controlled Code Understanding, Root-Cause Diagnosis, & Evidence Sufficiency Evaluation (`diag_suite_20261110T155155_6a09ee`): Paused patch generation and evaluated `deepseek-coder:6.7b-instruct` and `qwen2.5-coder:7b-instruct` across 18 stateless cleanroom diagnostic runs (`3` conditions A/B/C × `3` attempts, `seed=20261110`, `temperature=0.2`, `num_ctx=16384`, `max_output_tokens=2048`) using an independent pre-registered rubric (`v1.8.0-diagnostic`). Zero patches were generated and canonical hashes remained untouched (`source_modification_detected=false`). Qwen achieved `100.0%` (`9/9`) output validity at `20.054s` avg latency vs DeepSeek's `33.3%` (`3/9`, `0/3` in Condition C at `15,914` prompt tokens) at `242.367s` avg latency. Neither ~7B model achieved exact root-cause diagnosis (`0/12` valid runs exact) or populated `contradicting_evidence` (`0` across all runs); Condition A proved insufficient without `Coupon`/runtime data, Condition B improved uncertainty calibration (`100%` on Qwen), and Condition C both overflowed DeepSeek's `llama` tokenizer headroom and distracted Qwen on two attempts via uninvoked `CouponService.calculate_discount` code, isolating multi-step causal synthesis and runtime-grounded minimal evidence (`~4K` Condition A+) as the key bottlenecks before attempting a larger-model E4 repair.
   - On Prompt 19 Controlled Runtime-Grounded Evidence Experiment — Condition A vs. A+ (`diag_suite_20261111T032628_4d7882`): Evaluated byte-identical Condition A (`2,570` est. tokens) vs. compact runtime-grounded Condition A+ (`3,516` est. tokens, excluding uninvoked helpers and oracle branches) across `2 models × 2 conditions × 5 attempts = 20` randomized runs (`seed=20261111`, rubric `v1.9.0-diagnostic`). Condition A+ improved DeepSeek validity (`2/5 -> 5/5`) and grounding (`0.000 -> 0.650`) and lifted Qwen's 6-step causal chain score (`0.292 -> 0.500`, peaking at `5/6` on `#15`), yet both models failed the `>= 4/5` E4 retry gate (`0/5` Qwen & `1/5` DeepSeek exact loc; `0/5` complete 6-step chains; only `1/15` valid runs had non-empty `contradicting_evidence`; `recommend_e4_retry=false`). Post-hoc trace audit also surfaced a cleanroom range bug (`context_builder.py:101`) stripping executable conditional line `128` (`if settings.bug_mode and coupon.discount_type == "fixed_amount":`), informing the next prerequisite fix before running larger-model diagnostics.
   - On Prompt 20 Cleanroom Extraction Integrity & Condition A+ V2 Diagnostic (`diag_suite_20261111T044617_69baf2`): Replaced broad range deletion with AST- and token-aware extraction (`extract_cleanroom_checkout_ast`) preserving executable line `128` and all `41` non-oracle target statements (`ast_preserved=true`, bidirectional line mapping) while keeping Prompt 18 Condition A and Prompt 19 Condition A+ hashes byte-identical and resolving the Qwen `64`-char digest (`dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364`) directly via Ollama. Executed `2 models × 5 attempts = 10` live runs under `CONDITION_A_PLUS_V2` (`3,863` est. tokens, `context_sha256=d42f2af...`, `seed=20261120`, rubric `v1.9.0-diagnostic`). Schema validity reached `10/10` (`100%`), DeepSeek unsupported claims dropped to `0.000`, and Qwen shifted from symptom line `135` directly onto buggy expression line `134` in `4/5` runs (+ line `128` condition in `#01`). However, `0/10` runs achieved strict exact localization (`correct_symbol` / numeric causal synthesis gaps), `0/10` completed all 6 causal steps (mean `0.333` DeepSeek, `0.367` Qwen), and `0/10` populated `contradicting_evidence` (`0.95–1.00` overconfidence; `recommend_e4_retry=false`). With extraction integrity proven, the remaining bottleneck is confirmed to be ~7B multi-step reasoning and contradiction-checking capacity, indicating a stronger coding model evaluation (`14B–32B+` or frontier API) on `CONDITION_A_PLUS_V2` as the next diagnostic step.
   - On Prompt 21 Structured Diagnostic Reasoning Protocol vs. One-Shot Baseline on Frozen Prompt 20 Evidence (`diag_p21_suite_20261111T065348_e59453`): Isolated `loc_demoshop_bug001_report.json` benchmark persistence in `test_localization_demoshop_benchmark.py` (`f5c010e`), built an immutable Prompt 20 context loader (`7d4b8a2`) enforcing byte-exact recovery of `context_sha256 = d42f2af...` (`3,863` est. tokens), and ran `2 models × 2 protocols × 5 sequential runs = 20` calls (`seed=20261121`, `temperature=0.2`, `num_ctx=16384`, `max_output_tokens=2048`). DeepSeek collapsed from `5/5` validity (P1) to `0/5` under P2 (`2` hits at `2048` completion tokens + `3` invalid decimal/literal types). Qwen P2 reached `5/5` valid (`+20pp`), raised partial causal-chain (`0.458 -> 0.633`) and contract (`0.563 -> 0.750`) means, and identified `CheckoutService.process_checkout` + line `134` formula in Stage 4 (`5/5`) — yet still scored **`0/5` exact final localization** (`5/5` dropped `process_checkout` transferring Stage 4 -> Stage 6), `0/5` complete 6-step chains, `0/5` non-empty `contradicting_evidence` across both Stage 5 and Stage 6, `0/5` on `difference = 2200.00` (computing `1200 - 2400 = -1200.00` on `5/5`), and degraded grounding (`0.750 -> 0.450`) due to generic section citations (`recommend_e4_retry=false`, Gate A failed). Prompt structure alone cannot overcome these consistency, arithmetic, and contradiction-checking deficits on the installed ~7B models, motivating a stronger model comparison (`14B–32B+` upon user approval or frontier API) next.
   - On Prompt 22 Stronger Local Model Feasibility Assessment & `qwen2.5-coder:14b-instruct-q4_K_M` P1/P2 Evaluation (`diag_p22_suite_20261111T085024_0e6c47`, `diag_p22_p2_suite_20261111T120800_db466f`): Hardware and KV-cache audit (`RTX 5060 Laptop 8 GB` / `23.64 GiB` single-DIMM DDR5-5600 / `C:\ 19.03 GB` free) explained DeepSeek 6.7B MHA offloading (`8.00 GiB` KV at `16K`), ruled out `20B–32B` models (`17–26+ GiB`), and identified **`qwen2.5-coder:14b-instruct-q4_K_M`** (`14.8B`, `9.0 GB`, digest `9ec8897f...`) as the feasible local upgrade after relocating `OLLAMA_MODELS` to `D:\ollama-models` (preserving both 7B/6.7B digests and raising `C:\` free to `26.93 GB`). Runtime measurement confirmed **`11.58 GiB` total / `5.73 GiB` VRAM (`49% GPU / 51% CPU`)** at `num_ctx=16384`, completing `10` zero-error calls over frozen `d42f2af...` (`mean 237.88s` P1 / `374.31s` P2). `14B P1` improved causal-chain mean `+0.3084` over `7B P1` (`0.4583 -> 0.7667`), unlocking a controlled `14B P2` evaluation: `14B P2` fixed 7B's `-1200.00` subtraction error (`5/5 diff=2200.00`), achieved `100%` causal explanation (`1.000`), `100%` business contract understanding (`0.800`), `0.000` unsupported claims across all 6 stages, `0.1066` calibration error, and the first valid Stage 5 contradiction (`1/5`, `#03`), yet still tripped Gate A (`recommend_e4_retry=false`, `GATE_B_PARTIAL_LOCALIZATION_GAP`). Trace audit isolated three exact blockers: (1) Stage 4 -> Stage 6 schema transfer drop of `process_checkout` (`5/5` P2 runs captured it in Stage 4 `method_name` yet wrote `file:line` only in generic Stage 6 `location`), (2) `evaluator.py:120-123` strict literal co-occurrence (`discount_amount > subtotal`/`line 135` + `500`/`httpexception`) capping concise prose paraphrases at `5/6` (`step_5_guard_raises_failure=False` on `10/10` runs), and (3) persistent weak falsification (`4/5` missing meaningful Stage 5 rejection; `5/5` empty Stage 6 `contradicting_evidence`).
   - On Prompt 23 Diagnostic Contract Alignment, Semantic Evaluator v2, & Historical Post-Hoc Audit (`923c638`, `cc5663e`, `9c7550e`, read-only `posthoc_v2_reeval_p21_p22.json`): Introduced versioned `v2.2-diagnostic-contract` (`contract_v22.py`) aligning Stage 4 and Stage 6 around explicit structured localization (`file_path`, `class_name`, `method_name`, `line_start`/`line_end`, `defective_statement`, `supporting_evidence`) with zero Stage 4->6 backfill and strict stage-deference rejection; added `diagnostic-evaluator-v2` (`evaluator_v2.py`) replacing literal Step 5 substring coupling with 6 inspectable semantic causal-chain checks, grounding-enforced anti-keyword guards, and 6 Stage 5/6 falsification checks (`16` deterministic/adversarial tests passing in `test_diagnostic_evaluator_v2.py`); published `v2.2-structured-prompt` (`protocol_v22.py`, preserving Prompt 20/21 baselines intact); and executed a read-only post-hoc re-evaluation of all `30` historical Prompt 21 & Prompt 22 runs (`0` bytes altered). Under `diagnostic-evaluator-v2`, Qwen `14B P2 #04` (`diag_p22_p2_04_aff94953`) rose `0.8333 -> 1.000` (proving `v1.9.0` Step 5 string brittleness), while stricter arithmetic/grounding/anti-concurrence checks lowered 7B P2 (`0.6333 -> 0.1667`, `0/5` arith) and exposed `4/5` multi-supported errors on `14B P2` (`0/24` valid runs sound on falsification). Stopped cleanly at validation gate awaiting approval before running `v2.2-diagnostic-contract` live evaluations.
   - On Prompt 24 Historical Failure Attribution Audit & Prospective Readiness (`posthoc_v2_attribution_audit_p21_p22.json`, `SHA-256: 28b779cd...`; `POSTHOC_ATTRIBUTION_AUDIT_P21_P22.md`): Audited all `30` raw Prompt 21 & Prompt 22 manifests capability-by-capability without touching existing `posthoc_v2_reeval_p21_p22.json` (`aeefc79f...`) or evaluator code. Found that `24/24` genuine reasoning failure attribution is **partially supported** (`22/24` clearly demonstrated `D` failures on prompted capabilities, whereas `diag_p22_p1_04_6851360a` exhibited zero causal/localization/grounding reasoning defects and `diag_p22_p1_05_de5499a1` suffered evaluator regex + P1 schema confounds). Cataloged `EV-DEF-01` through `EV-DEF-05` read-only across `posthoc_v2_evaluator.py`, `evaluator_v2.py`, and `contract_v22.py`, preserved `N/A` strictly on unrequested P1 and schema-asymmetric Stage 6 capabilities, and verified `v2.2-diagnostic-contract` readiness for fair prospective live evaluation pending explicit approval.
   - On Prompt 25 Prospective Evaluator Hardening & Controlled Benchmark Readiness (`prompt25_prospective_readiness_v22.json`, `SHA-256: 543d74c2...`; `PROMPT25_PROSPECTIVE_EVALUATOR_READINESS.md`): Resolved `EV-DEF-01`–`EV-DEF-05` cleanly in prospective and attribution paths without altering historical P18–P24 artifacts or frozen `d42f2af...` bytes; decoupled domain-agnostic Layer A (`GenericContractEvaluator`, zero BUG-001 imports/constants) from benchmark-specific Layer B (`DiagnosticEvaluatorV2`, `generic_capability_claim_permitted=False`); aligned 7-field localization + `mechanism`/`supporting_evidence` symmetry across Stage 4 and Stage 6 Pydantic models and serialized `v2.2-structured-prompt` templates (`combined_prompt_sha256 = 1f982c5f...`); implemented `N/A`-safe prospective runner `DiagnosticV22Runner` (`ReproducibilitySpecV22`, `schedule_seed=20261125`); verified `15` deterministic regression tests (`test_p25_01`–`test_p25_15`, `50/50` targeted diagnostic tests, `377` backend tests passing with `2` pre-existing live-API-key tests skipped, `42/42` DemoShop tests); and stopped at the approval gate with **`READY_WITH_LIMITATIONS`** (documenting `OllamaClient` missing inference `seed`, `WorkflowArtifactStore` legacy P18–P20 loaders, 14B 49%/51% offload runtime, and single-benchmark scope).

---

## 6. Statistical Significance and Rigor

- **Repetitions**: Every stochastic experiment is repeated for a minimum of $N = 30$ independent runs using distinct random seeds.
- **Hypothesis Testing**: Non-parametric tests (Mann-Whitney U test for independent samples; Wilcoxon signed-rank test for paired comparisons) with significance threshold $\alpha = 0.01$.
- **Effect Size**: Vargha and Delaney's $\hat{A}_{12}$ non-parametric effect size measure to quantify the magnitude of improvement over baselines.

---

## 7. Developer Comprehension User Study

To assess the practical software engineering value of the Necessity Map and minimized workflows:
- **Participants**: 15–20 software engineers and graduate researchers.
- **Design**: Within-subjects randomized trial.
- **Tasks**: Participants are given failure scenarios and tasked with:
  1. Identifying the failure trigger.
  2. Authoring a reproducible regression test.
- **Conditions**: Group A receives raw HAR traces and error logs; Group B receives the ReplaySmith minimized workflow, Necessity Map, and passing look-alike.
- **Measurements**: Time-to-identification (minutes), diagnostic accuracy (graded rubric), and subjective NASA-TLX cognitive load index.

---

## 8. Threats to Validity

- **Construct Validity**: The definition of "failure preservation" requires robust signature matching to avoid conflating identical HTTP status codes with identical defects.
- **Internal Validity**: Flakiness in target applications or asynchronous background queues could distort replay counts. Mitigated by controlled reset fixtures and clock freezing.
  - Additionally, benchmark suite assertions must not conflate isolated workspace repairs with unpatched source imports (`demo-shop/pyproject.toml` `pythonpath = ["src"]` shadowing when running host pytest — mitigated by running Stage 4 exclusively inside the hardened `--network none` Docker sandbox mounting `/app/src:ro`) or inverse defect-switch tests (`test_motivating_workflow_bug_mode_fails` explicitly asserting `bug_mode=True` returns HTTP `500`, which conflicts with evaluating a permanent repair of BUG-001 under `bug_mode=True`).
- **External Validity**: Results observed on Python/FastAPI reference applications may not fully generalize to all languages or protocols. Mitigated by planning a second target framework in Phase 11.
  - Furthermore, engineering changes such as ReplaySmith's structured source-edit protocol and Context-Locked Source Repair remove diff-syntax errors and cross-file target drift (`exp_e4_full_methodology_c81bc152`, `exp_e4_full_methodology_7229fc9b`, `exp_e4_full_methodology_98dd246f`) without guaranteeing repair success on 7B-class models, where multi-line JSON string escaping, semantic arithmetic synthesis, or overly conservative `NO_CHANGE` attributions become the limiting factors. Single-defect comparisons ($N=1$) are diagnostic evidence rather than statistically powered claims.
  - Controlled code-understanding evaluations (`diag_suite_20261110T155155_6a09ee`, $N=3$ per cell, exploratory) further demonstrate that identical byte contexts produce sharply divergent token counts across model tokenizers (`15,914` tokens on `llama`/DeepSeek vs. `12,237` on `qwen2` under Condition C), and that including uninvoked dependency helper methods can distract ~7B models into cross-file misattribution.
  - Controlled Condition A vs. A+ trials (`diag_suite_20261111T032628_4d7882`, $N=5$ per cell, exploratory) confirm that compact runtime grounding improves DeepSeek format/grounding stability without unlocking reliable 7B causal falsification (`0/20` complete 6-step chains, `1/15` non-empty `contradicting_evidence`), and underscore validating cleanroom comment-filter bounds (`context_builder.py:101`) so executable branch headers (`line 128`) are preserved alongside sanitized defect comments.
  - Controlled Condition A+ V2 extraction-integrity verification (`diag_suite_20261111T044617_69baf2`, $N=5$ per model, exploratory) proves that AST- and token-aware branch restoration lifts schema validity (`10/10`) and shifts Qwen (`4/5`) onto line `134`, isolating ~7B symbol-binding, numerical causal chaining, and empty `contradicting_evidence` (`0/10`) rather than prompt truncation as the remaining diagnostic bottleneck.
  - Controlled Structured vs. One-Shot Protocol evaluation on frozen Prompt 20 context (`diag_p21_suite_20261111T065348_e59453`, $N=5$ per cell, exploratory) further confirms that multi-stage decomposition (`2048`-token budget) breaks DeepSeek (`0/5` valid) and exposes Stage 4 -> Stage 6 transfer loss (`5/5`), `-1200` subtraction drift (`5/5`), and `0/10` contradiction checking in Qwen, ruling out missing prompting structure as the sole blocker and demonstrating why benchmark tests must never mutate shared `storage/benchmarks/` reports read dynamically by experiments.
  - Controlled `14.8B` local evaluation (`diag_p22_suite_20261111T085024_0e6c47` P1 & `diag_p22_p2_suite_20261111T120800_db466f` P2, $N=5$ per cell, exploratory) demonstrates that `qwen2.5-coder:14b-instruct-q4_K_M` resolves `7B` arithmetic inversion (`2200.00` on `5/5`) and eliminates Stage 1–6 hallucinated refs (`0.000` unsup) under `49%/51%` GPU/CPU offload, while trace audit reveals that generic `final_diagnosis.location` formatting (`0/10` `process_checkout` echo despite `5/5` Stage 4 capture) and literal keyword matching (`evaluator.py:120-123` Step 5) interact with persistent model reluctance to refute alternatives cleanly (`1/5` Stage 5, `0/5` Stage 6).
  - Read-only `diagnostic-evaluator-v2` post-hoc auditing (`posthoc_v2_reeval_p21_p22.json`, $30$ historical runs) demonstrates why semantic causal evaluation must be paired with grounding, arithmetic, and anti-concurrence falsification checks: removing literal Step 5 string brittleness lifted `diag_p22_p2_04_aff94953` (`0.8333 -> 1.000`), whereas strict semantic/arithmetic validation lowered spurious `v1.9` scores on `7B P2` (`0.6333 -> 0.1667`), confirming that schema symmetry (`v2.2-diagnostic-contract`) and evaluator hardening are prerequisites before comparing models live again.
  - Capability-by-capability attribution auditing of the same $30$ Prompt 21 & Prompt 22 runs (`posthoc_v2_attribution_audit_p21_p22.json`, $28b779cd...$) cautions against conflating legacy prompt/schema omissions (`N/A`) with genuine model incapability: the `24/24` genuine reasoning failure attribution is only partially supported (`22/24` clean `D`, with `diag_p22_p1_04_6851360a` penalized only by P1 schema/falsification asymmetry and `diag_p22_p1_05_de5499a1` affected by `/ Decimal('100.00')` regex limits). Note also single-defect retrospective findings remain diagnostic rather than proof of general model limits.
  - Platform line-ending differences (CRLF vs LF on Windows) can introduce false integrity rejections if file hashes mix raw bytes with text-mode reads, mitigated in `validator.py` by validating canonical byte digests explicitly.
- **Reliability**: All test generators, seeds, and execution logs will be published in open evaluation packages for full independent reproducibility.
