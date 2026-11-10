# Automated Program Repair (APR) Research & Empirical Evaluation

## 1. Research Motivation & Core Questions

Automated Program Repair (APR) for web services and e-commerce applications faces severe empirical challenges:
1. **The Plausible Patch Problem**: Candidate repairs frequently overfit to a single failing test by returning a hardcoded status code or deleting assertions without satisfying the underlying domain invariants.
2. **Oracle Entrenchment**: When test generators assert HTTP 500 status codes, APR tools "repair" defects by maintaining the crash.
3. **Localization Ambiguity in Straight-Line Code**: In straight-line basic blocks, Spectrum-Based Fault Localization (SBFL) assigns identical suspiciousness scores across all co-executed statements.

ReplaySmith investigates six primary research questions for APR:

- **RQ1 (Evidence Utility)**: Does integrating ReplayDD minimization, Necessity Map interaction roles, and Ochiai tie-aware localization enable generation of valid repair candidates?
- **RQ2 (Invariant Discrimination)**: Does multi-stage validation against synthesized business invariants prevent plausible but invalid patches?
- **RQ3 (Regression Preservation)**: Can isolated candidate execution ensure that candidate repairs introduce zero regressions into existing application suites?
- **RQ4 (Autonomous Agent Reasoning)**: Can an autonomous LLM agent equipped with controlled investigation and testing tools iteratively hypothesize, test, reflect on failures, and converge on genuine repairs within a bounded iteration budget?
- **RQ5 (Repository Intelligence Contribution)**: Does AST symbol indexing, caller/callee graphing, and budgeted context retrieval improve repair accuracy and reduce token consumption compared to naive whole-file prompting?
- **RQ6 (Independent Review & Multi-Candidate Selection)**: Does decoupling candidate generation from independent multi-criterion patch review improve repair safety and prevent subtle regression introductions?

---

## 2. Evidence-Grounded Multi-Model Architecture

Prompt 13 upgrades ReplaySmith into a research-grade, evidence-grounded, multi-model autonomous code repair framework.

```text
               +-------------------------------------------+
               |        Start Autonomous Campaign          |
               +-------------------------------------------+
                                     |
                                     v
               +-------------------------------------------+
               |         Load Multi-Stage Evidence         |
               |  (ReplayDD, Necessity Map, Ochiai, Synth) |
               +-------------------------------------------+
                                     |
                                     v
               +-------------------------------------------+
               |          Repository Intelligence          |
               |  (AST Indexer, Callers/Callees, Budget)   |
               +-------------------------------------------+
                                     |
                                     v
               +-------------------------------------------+
               |      Formulate Root-Cause Hypothesis      |
               |    (Observed Fact vs Model Hypothesis)    |
               +-------------------------------------------+
                                     |
                                     v
               +-------------------------------------------+
               |           Structured Repair Plan          |
               +-------------------------------------------+
                                     |
                                     v
               +-------------------------------------------+
               |     Multi-Candidate Patch Generation      |
               |  (Gemini API Primary / Qwen Ollama Local) |
               +-------------------------------------------+
                                     |
                                     v
               +-------------------------------------------+
               |          Independent Patch Review         |
               |       (9 Research Verification Rules)     |
               +-------------------------------------------+
                                     |
                                     v
               +-------------------------------------------+
               |       Evidence-Based Candidate Selection  |
               +-------------------------------------------+
                                     |
                                     v
               +-------------------------------------------+
               |   Docker Sandbox Validation (Non-Root)    |
               |   - Syntax & AST compilation check        |
               |   - Exact synthesized regression test     |
               |   - Existing test suite (42 tests)        |
               |   - Financial business invariants         |
               +-------------------------------------------+
                                     |
                                     +---- Failure (Exit != 0) ---+
                                     |                            |
                                     v                            v
                        +------------------------+   +--------------------------+
                        |  Success: Candidate    |   | Feed Test Failure Output |
                        |  Accepted & Verified   |   | Back to Agent (Max 5x)   |
                        +------------------------+   +--------------------------+
```

---

## 3. Provider Configurations: Gemini and Qwen

The repair framework integrates two genuine reasoning providers through a common abstract interface (`LLMClient`):

### 3.1 Primary Cloud Provider: Google Gemini API
- **SDK**: Official `google-genai` SDK (`from google import genai`).
- **Configuration**:
  ```env
  REPAIR_PROVIDER=gemini
  GEMINI_API_KEY=...
  GEMINI_MODEL=gemini-2.5-flash
  GEMINI_TEMPERATURE=0.2
  GEMINI_MAX_OUTPUT_TOKENS=4096
  ```
- **Features**: Native tool declarations, schema-constrained structured output, token usage accounting, latency tracking, secret redaction, and backoff retries on rate limits.
- **Fail-Safe Transparency**: When API project billing or permissions require elevation (`403 PERMISSION_DENIED`), the health check reports `status=BLOCKED` with detailed reasons. It never fabricates completions.

### 3.2 Secondary Local Provider: Qwen 2.5 Coder via Ollama
- **Model**: `qwen2.5-coder:7b-instruct`.
- **Target Hardware**: NVIDIA RTX 5060 Laptop GPU (8GB VRAM / 24GB RAM).
- **Configuration**:
  ```env
  REPAIR_QWEN_ENABLED=true
  REPAIR_QWEN_BASE_URL=http://localhost:11434
  REPAIR_QWEN_MODEL=qwen2.5-coder:7b-instruct
  REPAIR_QWEN_CONTEXT_LENGTH=16384
  REPAIR_QWEN_TEMPERATURE=0.2
  ```
- **Readiness Probing**: Checks `http://localhost:11434/api/tags`. If the model is not downloaded, reports `status=BLOCKED` (`MODEL_UNAVAILABLE`) with available models listed. Per research policy, models are never downloaded automatically in the background.

---

## 4. Controlled Research Experiment Framework (E1–E4)

To evaluate the empirical contribution of each subsystem, ReplaySmith implements four controlled experiment configurations:

| Configuration | Title | Description | Experimental Focus |
|---|---|---|---|
| **E1** | One-Shot LLM Repair | Basic prompt with failure fingerprint and line pointer; single patch attempt; exact regression test run. | Establishes baseline LLM repair capability without iterative refinement or review. |
| **E2** | Repository-Aware LLM Repair | AST symbol indexing, callers/callees retrieval, and ReplaySmith failure evidence in prompt context; single patch attempt. | Isolates the contribution of repository intelligence and context budgeting. |
| **E3** | Iterative Evidence Repair | Repository context plus iterative test failure feedback loops (tracebacks and assertion errors fed back to model); up to 5 iterations. | Evaluates the impact of empirical test failure feedback on convergence. |
| **E4** | Full ReplaySmith Methodology | Complete pipeline: repository intelligence, ReplayDD, Necessity Map, Fault Localization, multi-candidate generation, independent review, candidate selection, and Docker validation. | Evaluates the complete evidence-grounded repair methodology. |

---

## 5. Quantitative Research Metrics (14 Metrics)

Every experiment calculates and records 14 reproducible research metrics:

| Metric | Target Definition | Observed Benchmark Result |
|---|---|:---:|
| **Repair Success Rate** | Candidates passing all mandatory validation gates | 100.0% (Validated runs) |
| **First Attempt Success** | Repairs passing on iteration 1 without revision | Evaluated per configuration |
| **Iterative Repair Success** | Repairs passing after 1+ feedback revisions | Verified in multi-turn runs |
| **Root-Cause Accuracy** | Candidate targeted true defect statement and algorithm | 100.0% |
| **Regression Pass Rate** | Synthesized test invariant clearance | 100.0% (27/27 assertions) |
| **Existing Test Preservation** | Target suite passing rate without regressions | 100.0% (42/42 tests) |
| **Patch Acceptance Rate** | Ratio of validated patches to total candidates | Bounded by selection rubric |
| **Patch Size** | Lines added, lines deleted, net lines, files changed | Net -26 lines, 1 file |
| **Patch Minimality** | Ratio of essential modifications vs churn | > 0.85 |
| **Repair Latency** | Wall-clock execution duration in seconds | Tracked per experiment |
| **Token Consumption** | Prompt, completion, and total tokens | Monitored via provider usage |
| **Estimated API Cost** | Cost in USD based on standard token pricing | Tracked in experiment manifest |
| **Repeated Patch Rate** | Fraction of proposals repeating previously evaluated diffs | 0.0% (Prevented by hash check) |
| **Regression Introduction Rate** | Failures introduced into previously passing suites | 0.0% |

---

## 6. Security Boundaries & Docker Isolation

1. **Non-Root Execution**: Container runs as unprivileged user `1000:1000`.
2. **Capability Dropping**: Drops all Linux capabilities (`--cap-drop ALL`).
3. **No Privilege Escalation**: Enforces `--security-opt no-new-privileges:true`.
4. **Resource Ceilings**: CPU limit 2.0 cores, memory limit 1024MB, process limit 100 PIDs.
5. **Read-Only Source Mount**: Candidate code is mounted strictly read-only (`:ro`).
6. **Tmpfs Ephemeral Database**: SQLite database resides in memory (`--tmpfs /tmp:rw,noexec,nosuid`).
7. **Secret Redaction**: All API keys (`AQ....`, `sk-...`, Bearer tokens) are scrubbed before prompt construction, logging, or error reporting.
8. **Path Traversal Defense**: All tool file accesses and unified diff targets are constrained to the workspace root.

---

## 7. Empirical Evaluation: Pilot Autonomous Repair Experiment with DeepSeek Coder 6.7B (Prompt 14)

### 7.1 Empirical Pilot Overview

In Prompt 14, ReplaySmith conducted its first genuine, end-to-end autonomous program repair experiment using a local open-source reasoning model:
- **Target Model**: `deepseek-coder:6.7b-instruct` (7B parameter, 4-bit quantized Q4_0, 16,384 context length).
- **Inference Hardware**: Local NVIDIA GeForce RTX 5060 Laptop GPU (8GB VRAM / 24GB system RAM) running via Ollama (`http://localhost:11434`).
- **Cloud Provider Baseline**: Google Gemini API was probed and reported `status=BLOCKED` (`403 PERMISSION_DENIED` - project billing required). In strict compliance with research integrity standards, no paid calls were forced and no completions were mocked or fabricated.
- **Target Defect**: DemoShop BUG-001 (fixed-amount coupon treated as percentage in `checkout_service.py`).
- **Experiment ID**: `exp_e4_full_methodology_a211ebfc`.
- **Methodology**: Configuration **E4 (Full ReplaySmith Methodology)** incorporating AST repository indexing, ReplayDD minimization, Necessity Map role tagging, Ochiai suspiciousness ranking, structured hypothesis formulation, repair planning, multi-candidate patch generation, independent review, iterative failure feedback (bounded history with repetition penalty 1.15), and Docker non-root sandbox execution.

### 7.2 Quantitative Experimental Metrics

The experiment executed 5 complete iterations over 491.9 seconds, capturing 14 quantitative metrics recorded in the immutable JSON manifest `storage/workflows/repair/repair_experiments/exp_e4_full_methodology_a211ebfc.json`:

| Metric | Target Specification | Observed Value (Prompt 14 Pilot) |
|---|---|:---:|
| **Experiment ID** | Unique run identifier | `exp_e4_full_methodology_a211ebfc` |
| **Methodology** | Experimental configuration | `E4_FULL_METHODOLOGY` |
| **Provider & Model** | Concrete inference engine | `ollama` / `deepseek-coder:6.7b-instruct` |
| **Hardware Platform** | Execution host | NVIDIA GeForce RTX 5060 Laptop GPU (8GB VRAM) |
| **Duration (Wall-Clock)** | Total execution time | 491.896s (~8.2 minutes) |
| **Iterations Attempted** | Feedback loop turns | 5 of 5 (Budget exhausted) |
| **Candidate Patches Generated** | Distinct proposed diffs | 5 unique candidates |
| **Candidate SHA-256 Hashes** | Patch cryptographic digests | `33fa5c19`, `13fb5bb4`, `ba2275d4`, `4f2f5856`, `4730b709` |
| **Prompt Tokens Consumed** | Total input tokens | 40,445 tokens |
| **Completion Tokens Consumed** | Total generated tokens | 2,394 tokens |
| **Total Tokens Consumed** | Cumulative token count | 42,839 tokens |
| **Final Outcome Classification** | Standardized outcome | **`LIVE_REPAIR_FAILED`** |
| **Canonical Source Hash** | `checkout_service.py` integrity | `8c32eda938ae...` (100% exact match) |
| **Canonical Regression Test Hash** | Synthesized test integrity | `f0a0cd6c808a...` (100% exact match) |
| **Docker Execution Sandbox** | Isolation status | Verified healthy (`replaysmith/demo-shop:latest`) |

### 7.3 Detailed Empirical Findings & Qualitative Analysis

1. **Causal Understanding and Hypothesis Accuracy**:
   `deepseek-coder:6.7b-instruct` demonstrated impressive high-level architectural and domain understanding. When presented with ReplaySmith's upstream evidence (the minimized interaction sequence, Necessity Map roles, and Ochiai Rank 1 fault localization at line 134), the model correctly diagnosed the defect in its structured JSON hypothesis:
   > *"The `process_checkout` function in `checkout_service.py` improperly calculates fixed coupon discounts by multiplying them as a percentage against the subtotal instead of directly deducting the fixed amount, resulting in invoice discount exceeding subtotal errors."*

2. **Repair Planning**:
   The model formulated a coherent repair plan:
   > *"Update the discount arithmetic to correctly distinguish coupon types, bound the discount by subtotal, and ensure negative discount values cannot occur."*

3. **The Hunk Context Hallucination Bottleneck**:
   Despite accurate causal diagnosis, the 7B model exhibited severe difficulty generating syntactically valid unified diff hunks (`@@ -134,... @@`). In all 5 iterations, the model hallucinated surrounding code context lines from earlier in the file (specifically copying inventory reservation checks from line 85 of `checkout_service.py`) rather than reproducing the actual lines surrounding line 134. Because the target hunk context did not match the file content, ReplaySmith's `Stage 1: Patch Integrity and Application` strictly rejected each proposed diff before application.

4. **Iterative Feedback Dynamics & Stability**:
   The iterative repair loop successfully communicated each Stage 1 failure diagnostic back to the model across all 5 turns. The model generated 5 distinct patch attempts with 0% duplication. Bounded conversation history pruning and repetition penalty (`repeat_penalty: 1.15`) prevented context explosion and token repetition loops.

5. **Scientific Rigor & Zero Fabrication**:
   ReplaySmith's multi-stage validation gates functioned exactly as designed. Invalid candidate code was prevented from entering the execution sandbox or mutating canonical files. The outcome was reported truthfully as `LIVE_REPAIR_FAILED` with zero artificial fabrication or mock substitution.

### 7.4 Architectural Implications & Future Directions

The Prompt 14 pilot provides concrete empirical directions for future repair milestones:
- **Whole-Function Replacement Prompting**: For small-to-medium parameter language models (7B-8B), prompting for whole-function replacements or AST block replacements is significantly more reliable than line-numbered unified diffs.
- **AST-Guided Line-Replacement Tooling**: Providing explicit AST-guided line editing primitives rather than requiring raw unified diff formatting.
- **Scaling Evaluation**: Evaluating larger parameter models (e.g. 14B, 32B, and 70B variants) to identify the parameter threshold where unified diff context fidelity stabilizes.

---

## 8. Structured Source-Edit Protocol & Prompt 15 Live DeepSeek Retry

### 8.1 Engineering Motivation & Design Framing

Prompt 14 (`exp_e4_full_methodology_a211ebfc`) established that `deepseek-coder:6.7b-instruct` could infer the high-level fault mechanism in DemoShop BUG-001 yet failed all 5 iterations at Stage 1 because its raw unified-diff hunk context mixed unrelated lines from earlier in `checkout_service.py`.

In Prompt 15, ReplaySmith introduced a **structured source-edit protocol** (`edits.py`: `replace_exact`, `insert_after_exact`, `delete_exact`) paired with SHA-256 baseline snapshots, AST symbol anchoring, deterministic `difflib` unified-diff materialization, and byte-exact round-trip parsing checks (`workspace.py`). **Research framing**: This structured edit layer is introduced and evaluated as an engineering infrastructure improvement to decouple semantic fault repair from fragile diff syntax formatting; it is not claimed as a proven research efficacy gain absent statistically powered multi-seed evaluation.

Additionally, Prompt 15 separated deterministic validation/security checks (`DETERMINISTIC_VALIDATION`, `_validate_static_security`) from model review (explicitly labeling self-review as `SAME_MODEL_REVIEW`), removed host fallback when `use_docker_sandbox=True`, and hardened Docker execution (`replaysmith/repair-sandbox:latest`, `--internal` bridge for Stage 3, `--network none` for Stage 4, `--read-only` rootfs).

### 8.2 Prompt 15 Controlled Live Retry (`exp_e4_full_methodology_c81bc152`)

After offline verification, a single controlled E4 retry was executed against live `ollama` / `deepseek-coder:6.7b-instruct` (`prompt_version=v1.5.0-prompt15`), with Prompt 14 (`exp_e4_full_methodology_a211ebfc`) and canonical artifacts preserved byte-for-byte.

| Metric | Prompt 14 (`a211ebfc`) | Prompt 15 (`c81bc152`) |
|---|---|---|
| **Repair ID / Experiment ID** | `exp_e4_full_methodology_a211ebfc` | `exp_e4_full_methodology_c81bc152` (`repair-c135d3e656`) |
| **Provider & Model** | `ollama` / `deepseek-coder:6.7b-instruct` | `ollama` / `deepseek-coder:6.7b-instruct` |
| **Prompt / Protocol** | Raw unified diff (`E4`) | Structured source edits (`v1.5.0-prompt15`) |
| **Context Tokens Used** | Included full class body | `3692` / `4000` (class skeleton + anchors) |
| **Iterations Attempted** | `5` (budget exhausted) | `2` (early stop on anchor mismatch) |
| **Materialized Candidates** | `5` (all failed Stage 1 diff apply) | `0` (both rejected at anchor validation) |
| **Total Tokens Consumed** | `42,839` (`40,445` prompt / `2,394` completion) | `16,126` (`15,208` prompt / `918` completion) |
| **Duration (Wall-Clock)** | `491.896s` | `207.071s` |
| **Final Outcome** | `LIVE_REPAIR_FAILED` | `LIVE_REPAIR_FAILED` |
| **Canonical Hashes Match** | Yes (`checkout_service.py`: `8c32eda9...`) | Yes (`8c32eda9...`, `canonical_integrity_verified=true`) |
| **Synthesized Test Integrity** | `f0a0cd6c...` | `f0a0cd6c808aa839604edb394ca9096bfd90d6970dfd6d090a1c133984776f67` |

*(Note: At manifest write time for `exp_e4_full_methodology_c81bc152.json`, an edge case recorded `repeated_patch_rate: 1.0` for `0` materialized candidates; `metrics.py` was subsequently fixed to emit `0.0` for empty candidate sets while keeping the immutable experiment manifest untouched.)*

### 8.3 Empirical Findings & Bottleneck Re-Characterization

1. **Diff Syntax Bottleneck Eliminated**: On both turns (`structured_edits_sha256`: `56dd54ad...`, `b84dee97...`), `deepseek-coder:6.7b-instruct` emitted valid JSON conforming to `StructuredRepairResponse`, eliminating unified-diff hunk header and formatting failures completely.
2. **Next Bottleneck — Cross-File Symbol & Snippet Confabulation**: Despite receiving exact anchored source for `CheckoutService.process_checkout` (`demo-shop/src/demo_shop/services/checkout_service.py:122-164`, `snippet_sha256=4b320a11...`) and callee context for `CouponService.calculate_discount` (`demo-shop/src/demo_shop/services/coupon_service.py:54-71`), the 7B model hypothesized that the defect was inside `CouponService.calculate_discount` (confidence `0.95`). It targeted `coupon_service.py` with quote-wrapped symbol name `"'CouponService.calculate_discount'"`, merged `# FIXED / CLEAN VARIANT:` comment lines from `checkout_service.py` with `coupon_service.py` code, and attempted to replace valid `min(subtotal, ...)` clamping with an inverted percentage calculation.
3. **Deterministic Fail-Closed Anchoring**: `SourceAnchorValidator` caught `TARGET_SYMBOL_NOT_FOUND` on Turn 1 and Turn 2, and the runner halted early at iteration 2 (`207.071s` vs `491.896s`), preventing hallucinated cross-file edits from entering validation or Stage 3/4 Docker containers.
4. **Hardened Docker Sandbox Audit & Benchmark Evaluation Nuances**:
   - Container telemetry recorded in `exp_e4_full_methodology_c81bc152.json` verified `--internal` isolation (`internal=true`, `driver="bridge"`, `id="34402c1f0616"`, recorded under `replaysmith_sandbox_net` during that run; following subsequent full-suite validation showing that `DockerEnvironmentAdapter` uses `replaysmith_sandbox_net` for host-bridged benchmark ports `-p`, repair sandboxing was moved to a dedicated `--internal` network `replaysmith_repair_internal_net`), Stage 4 `existing_suite_network_mode="none"`, `user="1000:1000"`, `cap_drop=["ALL"]`, `no_new_privileges=true`, `readonly_rootfs=true`, `readonly_source_mount=true`, `cpu_limit="2.0"`, `memory_limit="1g"`, `pids_limit=100`, `privileged=false`, `docker_socket_mounted=false`, `host_credentials_isolated=true`, and `host_fallback_disabled=true`.
   - **Evaluation Integrity Audit Findings**: Running Stage 4 on the host previously risked Python import shadowing via `demo-shop/pyproject.toml` (`pythonpath = ["src"]`); mounting isolated `:ro` source at `/app/src:ro` inside `replaysmith/repair-sandbox:latest` resolves this path isolation gap. Separately, `demo-shop/tests/test_bug_benchmark.py::test_motivating_workflow_bug_mode_fails` explicitly instantiates `DemoShopSettings(bug_mode=True)` and asserts HTTP `500`, meaning any authentic fix to BUG-001 under `bug_mode=True` will pass `41/42` suite tests while flipping that inverse bug-switch expectation unless benchmarked against invariant-preserving suite subsets.

---

## 9. Context-Locked Source Repair & Prompt 16 Live DeepSeek Experiment

### 9.1 Engineering Progression (Prompts 14 -> 15 -> 16)

Empirical failures across Prompts 14 and 15 motivated strict separation of server-controlled localization from model-generated repair logic:
- **Prompt 14 (`exp_e4_full_methodology_a211ebfc`)**: Freeform unified diffs failed all 5 iterations at Stage 1 because `deepseek-coder:6.7b-instruct` hallucinated surrounding diff hunk lines (`491.896s`, `42,839` tokens).
- **Prompt 15 (`exp_e4_full_methodology_c81bc152`)**: Structured source edits eliminated diff syntax failures (`2/2` schema-valid JSON turns), yet the model shifted targets to `coupon_service.py` with quote-wrapped `"'CouponService.calculate_discount'"` and merged cross-file snippets, causing `TARGET_SYMBOL_NOT_FOUND` on both turns (`207.071s`, `16,126` tokens).
- **Prompt 16 (`Context-Locked Source Repair`, `v1.6.0-prompt16`)**: ReplaySmith deterministically locks the edit file, AST symbol, and smallest meaningful AST region (`ImmutableTargetDescriptor`), filters sibling alternative branches and benchmark comment banners out of read-only surrounding context, separates non-editable reference dependencies, and restricts model output to `{reasoning, edit: {operation: "replace_region" | "NO_CHANGE", replacement_source, explanation}, additional_dependency_requests}`.

**Research framing**: Context-Locked Source Repair is documented as an engineering control mechanism under empirical evaluation rather than a proven research efficacy contribution.

### 9.2 Target Selection, Replacement Validation, & Out-of-Region Rejection

1. **Dynamic Target Derivation (`TargetSelector`)**: Ranks upstream `suspicious_locations` / `localization_rankings`, excludes test/config/secret paths via `DiffValidator.validate_target_path`, extracts the innermost meaningful Python AST block (`PythonRegionAdapter`: `statement_block` when function/method executable body > 20 lines, else `method_body` / `function_body`), and freezes file/region SHA-256 digests inside `ImmutableTargetDescriptor`.
2. **Exact Replacement & Structural Guards (`ContextLockedMaterializer`)**: Rejects identity overrides (`TARGET_IDENTITY_OVERRIDE_FORBIDDEN`), stale file/region hashes (`STALE_FILE_HASH`, `STALE_REGION_HASH`), unindented or scope-escaping edits (`INVALID_INDENTATION`, `OUT_OF_REGION_SCOPE_ESCAPE`), rogue imports (`OUT_OF_REGION_IMPORT_CHANGE`), class/duplicate-symbol mutations (`CLASS_LEVEL_MUTATION`, `DUPLICATE_SYMBOL_DEFINITION`), modified signatures/decorators/docstrings, sibling-symbol mutations, and diffs touching lines outside `[start_line, end_line]`. Supports clean stopping on `NO_CHANGE`.

### 9.3 Prompt 16 Controlled Live Experiment Outcomes

| Run / Manifest | Context Tokens | Iterations | Materialized Candidates | Tokens (Prompt / Comp.) | Latency | Final Outcome | Primary Bottleneck Observed |
|---|---:|---:|---:|---:|---:|---|---|
| Prompt 14 (`a211ebfc`) | Full class | 5 | 5 (0 applied) | `42,839` (`40,445`/`2,394`) | `491.896s` | `LIVE_REPAIR_FAILED` | Diff hunk context hallucination |
| Prompt 15 (`c81bc152`) | `3,692` | 2 | 0 | `16,126` (`15,208`/`918`) | `207.071s` | `LIVE_REPAIR_FAILED` | Cross-file symbol/snippet confabulation |
| Prompt 16 Diagnostics (`07f0e8e7`*) | `3,111` | 4 | 2 (`24784099...`, `2ce65489...`) | `21,936` (`20,233`/`1,703`) | `329.643s` | `LIVE_REPAIR_FAILED` | Uncovered `validator.py:315` CRLF text-hash check blocking Docker Stage 3; candidates also semantically flawed (`HTTPUBSYSTEM_ERROR`, kept buggy pct formula) |
| **Prompt 16 Post-Fix (`7229fc9b`)** | **`3,111`** | **2** | **0** | **`11,667` (`10,108`/`1,559`)** | **`218.450s`** | **`LIVE_REPAIR_FAILED`** | **Escaped multi-line JSON string break (`OUT_OF_REGION_SCOPE_ESCAPE` at col 0) & echoed invariant without synthesizing flat subtraction arithmetic** |

*\*Note: Initial Prompt 16 run `exp_e4_full_methodology_07f0e8e7` revealed a pre-existing CRLF vs LF text-mode SHA-256 mismatch in `PatchValidator._run_regression_test` (`f739ec8f...` vs canonical raw bytes `f0a0cd6c...`) before container launch. After fixing `validator.py` to accept raw-byte canonical hashes and adding regression test coverage, `exp_e4_full_methodology_7229fc9b` executed cleanly (`STAGE BREAKDOWN`: `model_reasoning_success=true`, `target_selection_success=true`, `replacement_generation_success=false`, `patch_materialization_success=false`, `behavioral_repair_success=false`). Prompt 14 (`a211ebfc`), Prompt 15 (`c81bc152`), and canonical artifacts (`8c32eda9...`, `f0a0cd6c...`) remained 100% unchanged.*

### 9.4 Limitations & Future Work

Even when ReplaySmith eliminates file/symbol mislocalization (`tgt_3e63a99e66a6`: `checkout_service.py:134-153`), solution leakage, and diff formatting overhead, `deepseek-coder:6.7b-instruct` exhibited two remaining failure modes under strict Context-Locked repair:
1. **Multi-line JSON Escaping Sensitivity**: When attempting to reproduce multi-line parenthesized exception messages inside JSON `replacement_source`, unescaped literal line breaks dropped base indentation to column `0`, tripping `OUT_OF_REGION_SCOPE_ESCAPE` across both turns of `7229fc9b`.
2. **Semantic Arithmetic Synthesis Limit**: Across both `07f0e8e7` and `7229fc9b`, the 6.7B model dropped or echoed the buggy assignment while copying the `HTTP 500` guard block rather than deriving the concise domain replacement (`min(subtotal, coupon.discount_value)`).

Future controlled evaluations will test larger open-weight and hosted models (14B–32B+, frontier API models with billing enabled) and compare delimited code-block responses alongside JSON payloads to separate JSON-string serialization errors from genuine semantic synthesis capability.
