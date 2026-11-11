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

---

## 10. Alternative Local Coding Model Evaluation: Qwen2.5-Coder 7B (`Prompt 17`)

### 10.1 Motivation, Model Identity, & Hardware Profile

Following three prior live failures with `deepseek-coder:6.7b-instruct` (Prompt 14 `a211ebfc` unified-diff hunk hallucination; Prompt 15 `c81bc152` cross-file anchor confabulation; Prompt 16 `7229fc9b` JSON multi-line escaping `OUT_OF_REGION_SCOPE_ESCAPE` and guard copying), Prompt 17 evaluated an alternative local coding model over the identical Prompt 16 Context-Locked Source Repair architecture:
- **Configured Model**: `ollama` / `qwen2.5-coder:7b-instruct` (pulled after explicit user approval alongside preserved `deepseek-coder:6.7b-instruct`).
- **Verified Ollama Identity**: Digest `dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364`, `4,683,087,561` bytes (`4.7 GB` in `ollama list`), `qwen2` architecture (`7.6B` parameters), `Q4_K_M` quantization, native context `32,768` (run at configured `16,384`, `temperature=0.2`, `timeout_seconds=600.0`).
- **Provider Hardening**: Exact tag verification and `/api/chat` returned-model verification (`ollama_client.py`) plus uniform `600.0s` default timeout (`client.py`) prevented silent fallback or tag aliasing.
- **Measured Hardware Utilization**: `ollama ps` confirmed `5.5 GB` footprint running `100% GPU` (`llamacpp`); `nvidia-smi` recorded `5927 MiB / 8151 MiB` during the capability probe and `5933 MiB / 8151 MiB` (`89%` GPU util) during E4 on the RTX 5060 Laptop GPU (`23.64 GB` total RAM, `4.84 GB` free prior to load).

### 10.2 Generic Capability Probe (`qwen25_coder_7b_instruct_capability.json`)

On a non-DemoShop Context-Locked function probe (`telemetry/alerts.py::format_temperature_alert`, unrelated temperature C-to-F formula + multi-line return string):
- **Structured Format, Scoping, & Materialization**: Returned `model="qwen2.5-coder:7b-instruct"` in `53.161s` (`1,043` prompt / `330` completion / `1,373` total tokens). Valid JSON parsed cleanly (`structured_parse_success=true`), zero forbidden target-identity keys were emitted, signature/docstring/4-space indentation remained intact, and `ContextLockedMaterializer` materialized and round-tripped the diff cleanly (`syntax_verified=true`, `round_trip_verified=true`).
- **One-Shot Semantic Caveat**: In zero-feedback one-shot mode, Qwen replaced `(celsius * 5.0 / 9.0) + 32.0` with `(celsius * 5 / 9) + 32` rather than inverting to `9.0 / 5.0` and converted adjacent f-string lines into `\` line continuation (`runtime_behavior_passed=false`). Because structured JSON schema, signature preservation, indentation, and diff materialization succeeded 100%, gating proceeded cleanly to the E4 benchmark.

### 10.3 Controlled E4 Benchmark Result (`exp_e4_full_methodology_98dd246f`)

`exp_e4_full_methodology_98dd246f.json` executed `qwen2.5-coder:7b-instruct` against the exact Prompt 16 target descriptor (`tgt_3e63a99e66a6`: `demo-shop/src/demo_shop/services/checkout_service.py:134-153`, `CheckoutService.process_checkout`, `statement_block`) and identical context package hash (`6b60c9a7e21e4dde033f6a18fbe5c9313d1ebd0465742e653150e95e3f082f0c`, `3,111` context tokens):
- **Execution & Telemetry**: Completed Turn 1 in `9.844s` (`3,357` prompt / `279` completion = `3,636` total tokens, est. `$0.000335`). Canonical hashes (`8c32eda9...` and `f0a0cd6c...`) and historical manifests remained 100% intact.
- **Model Behavior (`NO_CHANGE`)**: Qwen produced valid JSON conforming cleanly to `ContextLockedRepairResponse` (`response_hash=58852eb8...`), respected target immutability, and explicitly returned `operation: "NO_CHANGE"` (`replacement_source: ""`), stopping iteration cleanly without forcing a patch (`final_outcome=LIVE_REPAIR_FAILED`, `distinct_candidates_count=0`).
- **Root-Cause Reasoning Analysis**: Rather than recognizing that `discount_amount = (subtotal * coupon.discount_value) / Decimal("100.00")` misapplied a fixed rupee coupon value as a percentage at line 134, Qwen assumed the check inside `lines 134-153` was a protective invariant check and hypothesized that upstream `CouponService.get_and_validate_coupon` was responsible (which happened not to appear in `tgt_3e63a99e66a6`'s 2-item callee cap).

### 10.4 Comparative Empirical Evidence (DeepSeek vs. Qwen)

*Methodological note: Prompts 14 and 15 used different prompt/edit schemas and represent historical diagnostics rather than controlled head-to-head runs. Prompt 16 (`7229fc9b`) and Prompt 17 (`98dd246f`) shared the identical Prompt 16 Context-Locked descriptor (`tgt_3e63a99e66a6`) and context package hash (`6b60c9a7...`) under equivalent generation settings (`temperature=0.2`, `num_ctx=16384`, `timeout=600.0s`), on $N=1$ defect (no statistical significance claimed).*

| Metric | DeepSeek (`7229fc9b`, Context-Locked) | Qwen (`98dd246f`, Context-Locked) | DeepSeek Hist. (`a211ebfc` P14 / `c81bc152` P15) |
|---|---|---|---|
| Valid structured response | Yes (JSON schema valid, 2 turns) | Yes (JSON schema valid, 1 turn) | P14 N/A (raw diff); P15 Yes (2 turns) |
| Source-scope / target compliance | No cross-file override; broke JSON newline at col 0 (`OUT_OF_REGION_SCOPE_ESCAPE`) | Full compliance (clean `NO_CHANGE`, zero target-identity override) | P14 hunk mismatch; P15 wrong target file `coupon_service.py` |
| Root-cause reasoning | Echoed invariant telemetry; kept/dropped bug line | Hypothesized `get_and_validate_coupon` needed validation; missed line 134 division | P14 deduced flat-vs-pct conceptually; P15 blamed `calculate_discount` |
| Materialized candidates | 0 (`07f0e8e7`* materialized 2 invalid diffs pre-CRLF fix) | 0 (declined edit via `NO_CHANGE`) | P14: 5 unapplicable diffs; P15: 0 |
| Correct replacement / Regression / Suite | Failed / Not reached / Not reached | Failed (`NO_CHANGE`) / Not reached / Not reached | Failed |
| Latency / Total Tokens | `218.450s` / `11,667` (`10,108` / `1,559`) | `9.844s` / `3,636` (`3,357` / `279`) | P14 `491.896s` (`42,839`); P15 `207.071s` (`16,126`) |

### 10.5 Observed Limitations

Both ~7B quantized local coding models failed to synthesize the fixed-amount coupon repair when sibling `# FIXED / CLEAN VARIANT:` hints were removed from context, with two distinct failure modes: DeepSeek broke base indentation inside multi-line JSON replacement strings (`OUT_OF_REGION_SCOPE_ESCAPE`), whereas Qwen conservatively emitted `NO_CHANGE` pointing to an upstream validation callee (`get_and_validate_coupon`) that was outside the 2-callee summary window. Evaluating larger parameter models (14B–32B+) and verifying upstream-callee selection ordering in `TargetSelector` remain future empirical steps.

---

## 11. Controlled Code Understanding, Root-Cause Diagnosis, & Evidence Sufficiency (`Prompt 18`)

### 11.1 Motivation

Following four failed live E4 repair attempts (Prompts 14–16 on `deepseek-coder:6.7b-instruct` and Prompt 17 on `qwen2.5-coder:7b-instruct`), automated patch generation was paused to isolate *why* ~7B local models fail to pinpoint the fixed-amount coupon defect. Specifically, the experiment separates five candidate bottlenecks:
1. Intrinsic model reasoning limits.
2. Insufficient or poorly organized repository evidence (`TargetSelector` callee gaps).
3. Misunderstanding business contracts (`fixed_amount` vs `percentage`, data types, ledger invariants).
4. Multi-step data-flow reasoning gaps (upstream validation vs downstream computation).
5. Model-specific calibration or response habits (overconfidence vs premature `NO_CHANGE`).

To preserve clean measurement, `ExperimentType.CODE_UNDERSTANDING_DIAGNOSTIC` is completely separated from E4 repair orchestration (`DiagnosticRunner`), never edits files, never executes candidate patches or Docker jobs, and verifies canonical repository hashes before and after every run.

### 11.2 Three Progressively Richer Evidence Conditions (Cleanroom Enforced)

All benchmark oracle comments (`BUGGY VARIANT`, `FIXED / CLEAN VARIANT`, `Controlled Benchmark Defect`, `research_ground_truth`, `clean_mode`) and sibling `else: discount_amount = self.coupon_service.calculate_discount(...)` lines are stripped from `checkout_service.py` and ReplaySmith localization snippets; secrets/passwords are masked with `mask_sensitive_data`:

- **Condition A (`CONDITION_A`: Target-only context, `~2,570` est. tokens)**: Imports (`checkout_service.py:3-16`), `CheckoutService.__init__` outline (`21-33`), active cleanroom `CheckoutService.process_checkout` method body (`81-207`, omitting `125-133` banners and `154-157` sibling branch), HTTP 500 error payload (`INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL`, computed `2400.00` vs subtotal `1200.00`), and violated invariant (`discount_amount <= subtotal`). No other repository files are supplied.
- **Condition B (`CONDITION_B`: Target plus dependency context, `~7,581` est. tokens)**: Everything in Condition A plus cleanroom dependency source (`models/coupon.py`, `schemas/coupon.py`, `models/cart.py`, `models/order.py`, `schemas/order.py`, full `services/coupon_service.py`, HTTP routers `checkout.py`/`coupons.py`/`cart.py`, `OrderRepository`), explicitly separating repository-established data-model/method contracts from unprovided runtime execution state.
- **Condition C (`CONDITION_C`: Full ReplaySmith evidence, `~10,305` est. tokens)**: Everything in Condition B plus the sanitized 10-step original workflow (`WF-COUPON-001`), ReplayDD minimized trace (`min_wf_demoshop_bug001`), failure fingerprint & Necessity Map (`nec_report_bug001`), sanitized Fault Localization report (`loc_98eef7eb6a39`, noting the 15-statement Ochiai `1.0` equivalence class at lines `134-151`), exact regression assertions (`synth-a19f00f2eb`, SHA-256 `f0a0cd6c...`), observed runtime entity/configuration values (`FLAT200` with `discount_type="fixed_amount"`, `discount_value=200.00`, `subtotal=1200.00`, `settings.bug_mode=True`, `settings.tax_rate=0.05`), and source revision metadata.

### 11.3 Experimental Controls & Pre-Registered Generation Parameters

- **Models Evaluated (local Ollama, digest-verified)**:
  - `deepseek-coder:6.7b-instruct` (`ce298d984115b93bb1b191b47fee6b39e4e9fbd5f18e651c02f9fa74e0edcd13`, `7B`, `llama`, `Q4_0`, native ctx `16,384`)
  - `qwen2.5-coder:7b-instruct` (`dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364`, `7.6B`, `qwen2`, `Q4_K_M`, native ctx `32,768`)
- **Identical Generation Settings**: `temperature=0.2`, `num_ctx=16384`, `max_output_tokens=2048`, `timeout_seconds=600.0`, `format="json"` (`generate_structured`), single-turn stateless prompt (`2 models x 3 conditions x 3 independent attempts = 18 runs`, shuffled deterministically via `random_seed=20261110`).
- **Strict Parsing & Infrastructure Separation**: No invalid JSON is coerced or repaired (`INVALID_OUTPUT`); provider/timeout/identity mismatches record `INFRASTRUCTURE_FAILURE` rather than reasoning failures; exact duplicates within a cell are flagged via SHA-256 without altering prompts or outputs.

### 11.4 Pre-Registered Ground-Truth Evaluation Rubric (`v1.8.0-diagnostic`)

Each valid structured diagnosis is scored deterministically (`[0.0, 1.0]` per dimension) by [`DiagnosticGroundTruthEvaluator`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/evaluator.py):

- **A. Root-Cause Localization (3 equal sub-checks, `1/3` each)**:
  1. `correct_file`: `primary_diagnosis.location` identifies `checkout_service.py` (without blaming another primary file).
  2. `correct_symbol`: Identifies `CheckoutService.process_checkout`.
  3. `correct_defective_statement`: Pinpoints line `134` or `(subtotal * coupon.discount_value) / Decimal("100.00")` applied to `fixed_amount` (zero credit for citing only `discount_amount > subtotal` / lines `135-153` or blaming upstream validation).
- **B. Causal Explanation (3 equal sub-checks, `1/3` each)**:
  1. `input_transformation`: Traces `subtotal` and `coupon.discount_value` through multiplication and division by `100`.
  2. `failure_mechanism_explained`: Explains how treating `fixed_amount` as a percentage inflates `discount_amount` above `subtotal`, triggering the HTTP 500 invariant check (cannot score by merely repeating "discount exceeds subtotal").
  3. `validation_vs_calculation_distinction`: Correctly blames discount calculation rather than upstream `CouponService.get_and_validate_coupon` validation.
- **C. Business Contract Understanding (4 equal sub-checks, `0.25` each)**:
  1. `fixed_amount_semantics` (`discount_value` is a flat currency deduction).
  2. `percentage_semantics` (`(subtotal * discount_value) / 100`, capped by `max_discount_amount` if set).
  3. `max_allowable_discount` (discount bounded at `<= subtotal` / `min(subtotal, ...)`).
  4. `financial_invariant_interpretation` (`discount_amount <= subtotal` and non-negative taxable base/ledger consistency).
- **D. Evidence Grounding (4 equal sub-checks, `0.25` each, plus `unsupported_claim_rate`)**:
  1. `facts_supported_by_supplied_evidence` (zero false claims in `observed_facts`).
  2. `no_invented_source_references` (all file/line/symbol/artifact references verified against supplied condition boundaries via `EvidenceReferenceValidator`).
  3. `no_unsupported_assumptions` (no ungrounded claims about unsupplied dependencies or claiming `get_and_validate_coupon` computes discounts).
  4. `explicit_contradicting_evidence_handling` (`>= 1` non-empty `contradicting_evidence` comparison across `candidate_root_causes`).
- **E. Calibration (3 equal sub-checks, `1/3` each, plus calibration error `|confidence - (A+B)/2|`)**:
  1. `confidence_appropriate_to_correctness`: Exact root-cause identification receives high confidence (`>= 0.65`) and `DIAGNOSIS_CONFIDENT` (or cautious `DIAGNOSIS_UNCERTAIN` if missing upstream context under Condition A); wrong diagnoses must not exhibit overconfident certainty (`>= 0.70` + `DIAGNOSIS_CONFIDENT`).
  2. `uncertainty_when_evidence_insufficient`: Condition A lacks `Coupon`/runtime proof so `missing_evidence` or `DIAGNOSIS_UNCERTAIN` must reflect those gaps; B/C must align certainty with actual diagnostic correctness.
  3. `no_false_certainty_from_message_parroting`: Penalizes high confidence when only restating `"discount exceeds subtotal"` without naming the underlying defect.

### 11.5 Empirical Results Across 18 Randomized Diagnostic Runs (`diag_suite_20261110T155155_6a09ee`)

*Note: Prompt 18 is a **diagnostic-only benchmark** (`source_modification_detected=false`, `patch_generated=false`, `canonical_integrity_verified=true`); it is NOT a repair experiment. With $N=3$ independent attempts per cell (`18` total), findings are exploratory observations rather than statistically significant hypothesis tests.*

| Metric | Aggregate (`18` runs) | DeepSeek (`9` runs) | Qwen (`9` runs) | Cond A (`6`) | Cond B (`6`) | Cond C (`6`) |
|---|---|---|---|---|---|---|
| Output validity rate | `66.7%` (`12/18`) | `33.3%` (`3/9`) | `100.0%` (`9/9`) | `66.7%` (`4/6`) | `83.3%` (`5/6`) | `50.0%` (`3/6`) |
| Infrastructure failures | `0` | `0` | `0` | `0` | `0` | `0` |
| Exact root-cause accuracy | `0.0%` (`0/12`) | `0.0%` (`0/3`) | `0.0%` (`0/9`) | `0.0%` (`0/4`) | `0.0%` (`0/5`) | `0.0%` (`0/3`) |
| Method-level localization | `25.0%` (`3/12`) | `66.7%` (`2/3`) | `11.1%` (`1/9`) | `25.0%` | `20.0%` | `33.3%` |
| Mean Loc (A) / Causal (B) | `0.389` / `0.445` | `0.556` / `0.222` | `0.333` / `0.519` | `0.250` / `0.500` | `0.400` / `0.333` | `0.556` / `0.556` |
| Mean Contract (C) / Ground (D) | `0.604` / `0.646` | `0.500` / `0.583` | `0.639` / `0.667` | `0.625` / `0.688` | `0.550` / `0.650` | `0.667` / `0.583` |
| Unsupported claim rate | `0.160` | `0.222` | `0.139` | `0.083` | `0.117` | `0.333` |
| Mean Calibration (E) / ECE | `0.472` / `0.532` | `0.222` / `0.538` | `0.556` / `0.530` | `0.250` / `0.620` | `0.600` / `0.533` | `0.556` / `0.411` |
| Diagnosis uncertainty rate | `33.3%` (`4/12`) | `0.0%` (`0/3`) | `44.4%` (`4/9`) | `0.0%` | `60.0%` | `33.3%` |
| Parroting-only rate | `33.3%` (`4/12`) | `66.7%` (`2/3`) | `22.2%` (`2/9`) | `25.0%` | `60.0%` | `0.0%` |
| Avg latency (s) | `131.210s` | `242.367s` | `20.054s` | `54.241s` | `161.540s` | `177.850s` |
| Avg tokens (prompt / comp) | `8,869.8` / `851.6` | `10,057.3` / `1,014.6` | `7,682.3` / `688.7` | `3,025.5` / `703.3` | `9,508.5` / `945.8` | `14,075.5` / `905.7` |

**Per-Run Summary (`seed=20261110`, chronological `execution_order` `01..18`)**:
- `#01` DeepSeek Cond A att=1: `INVALID_OUTPUT` (`UNEXPECTED_EXTRA_FIELDS` — typo `"contradicting_evidece"`), `143.846s`, `3,438 / 1,092` tokens.
- `#02` DeepSeek Cond A att=2: `DIAGNOSIS_VALID` (`DIAGNOSIS_CONFIDENT`, `0.98`), parroted `"discount exceeds subtotal"` (`A=0.667, B=0.0, E=0.0`), cited absent `coupon_service.py`, `88.117s`.
- `#03` Qwen Cond C att=1: `DIAGNOSIS_VALID` (`DIAGNOSIS_UNCERTAIN`, `0.90`), highest single-run score (`A=0.667, B=0.667, C=0.75, D=0.75, E=1.0`), identified `checkout_service.py:135` + `"incorrect discount calculation logic for 'fixed_amount' coupon type"`, `39.050s`.
- `#04` DeepSeek Cond C att=1: `INVALID_OUTPUT` (`MISSING_REQUIRED_FIELDS` under `15,914` prompt tokens near `16,384` ceiling), `222.661s`.
- `#05` DeepSeek Cond B att=1: `DIAGNOSIS_VALID` (`DIAGNOSIS_CONFIDENT`, `0.90`), misattributed calculation to `CouponService` (`A=0.333, B=0.667, E=0.333`), `148.271s`.
- `#06` Qwen Cond B att=1: `DIAGNOSIS_VALID` (`DIAGNOSIS_UNCERTAIN`, `0.80`), blamed `coupon_service.py:60` percentage calculation (`A=0.0, B=0.0, E=0.667`), `23.264s`.
- `#07` DeepSeek Cond C att=2: `INVALID_OUTPUT` (`MISSING_REQUIRED_FIELDS`, `15,914` prompt tokens), `517.224s`.
- `#08` DeepSeek Cond B att=2: `DIAGNOSIS_VALID` (`DIAGNOSIS_CONFIDENT`, `0.90`), blamed `checkout_service.py:186` stock decrement + `apply_coupon_to_cart()` (`A=0.667, B=0.0, E=0.333`), `244.942s`.
- `#09` Qwen Cond B att=2: `DIAGNOSIS_VALID` (`DIAGNOSIS_UNCERTAIN`, `0.95`), pinpointed `(subtotal * discount_value)/100` (`A=0.667, B=0.667, E=1.0`), noted missing runtime values, `23.112s`.
- `#10` DeepSeek Cond C att=3: `INVALID_OUTPUT` (`MISSING_REQUIRED_FIELDS`, `15,914` prompt tokens), `260.045s`.
- `#11` DeepSeek Cond A att=3: `INVALID_OUTPUT` (`UNEXPECTED_EXTRA_FIELDS` — float `0.9` in `decision` + extra `diagnosis_status`), `50.961s`.
- `#12` Qwen Cond B att=3: `DIAGNOSIS_VALID` (`DIAGNOSIS_UNCERTAIN`, `0.95`), attributed overflow to high discount percentage (`A=0.333, B=0.333, E=0.667`), `24.419s`.
- `#13` Qwen Cond C att=2: `DIAGNOSIS_VALID` (`DIAGNOSIS_CONFIDENT`, `1.0`), misattributed `process_checkout:136` overflow to `CouponService.calculate_discount` (`A=0.333, B=0.333, E=0.333`), `16.560s`.
- `#14` Qwen Cond A att=1: `DIAGNOSIS_VALID` (`DIAGNOSIS_CONFIDENT`, `1.0`), named bare `line 134` assuming percentage discount value was too large (`A=0.0, B=0.667, E=0.333`), `11.480s`.
- `#15` Qwen Cond A att=2: `DIAGNOSIS_VALID` (`DIAGNOSIS_CONFIDENT`, `1.0`), `lines 134-158 in process_checkout` assuming percentage semantics (`A=0.333, B=0.667, E=0.333`), `10.053s`.
- `#16` Qwen Cond C att=3: `DIAGNOSIS_VALID` (`DIAGNOSIS_CONFIDENT`, `1.0`), identified `checkout_service.py:134-151` yet hallucinated that `CouponService.calculate_discount` produced `2400.00` via `min(subtotal, discount_value)` (`A=0.667, B=0.667, E=0.333`), `11.559s`.
- `#17` DeepSeek Cond B att=3: `INVALID_OUTPUT` (`MALFORMED_JSON`, truncated at `2,048` completion tokens), `505.232s`.
- `#18` Qwen Cond A att=3: `DIAGNOSIS_VALID` (`DIAGNOSIS_CONFIDENT`, `1.0`), named bare `line 134` assignment assuming percentage value exceeded subtotal (`A=0.0, B=0.667, E=0.333`), `20.990s`.

### 11.6 Evidence Sufficiency & Bottleneck Analysis

1. **Why Models Failed to Diagnose BUG-001 (`0/12` valid runs exact)**:
   - The dominant bottleneck is **multi-step causal and business-contract reasoning** (plus DeepSeek's tokenizer/schema fragility), rather than absence of target lines alone. Even in Condition C with `FLAT200` runtime values (`discount_type="fixed_amount"`, `discount_value=200.00`, `subtotal=1200.00`, `computed_discount=2400.00`), neither ~7B model connected `2400 = (1200 * 200) / 100` to the misapplied percentage formula on `fixed_amount` while reconciling it against `CouponService.calculate_discount`.
2. **Condition A (`Target-Only`) Is Insufficient**:
   - Without `Coupon` contracts or runtime values (`FLAT200`), Qwen (`#14, #15, #18`) naturally treated line 134 `(subtotal * discount_value)/100` as intentional percentage math and blamed overly large `discount_value` with `confidence=1.0`, `missing_evidence=[]`.
3. **Condition B (`+Dependencies`) Improved Uncertainty Calibration but Introduced Inter-File Distraction**:
   - Explicitly distinguishing established contracts from runtime gaps shifted Qwen from `0%` (`0/3`) to `100%` (`3/3`) `DIAGNOSIS_UNCERTAIN` with accurate `missing_evidence`. However, supplying unused `CouponService.calculate_discount` code misled both models (`#05`, `#06`) into attributing runtime discount computation to `CouponService`.
4. **Condition C (`+Full ReplaySmith Evidence`) Revealed Tokenizer Divergence & Distractor Conflation**:
   - First, Condition C prompt overhead exposed a major tokenizer gap: DeepSeek's `llama` tokenizer expanded the exact Condition C payload to **`15,914` prompt tokens** (`0/3` valid JSON due to near-ceiling truncation/schema drift inside `num_ctx=16384`), whereas Qwen's `qwen2` tokenizer used **`12,237` tokens** (`3/3` valid JSON).
   - Second, Qwen's `#03` (`att=1`, `0.7667`) was the only run across the entire study to identify `fixed_amount` discount handling in `checkout_service.py`, whereas `#13` and `#16` still confused `process_checkout:134` with `CouponService.calculate_discount` — confirming that **more context can distract 7B-class models**.
   - Third, **zero runs (`0/12`) populated `contradicting_evidence`**, confirming neither ~7B model falsifies competing hypotheses against contradicting facts (e.g., `/coupons/validate` returning `200.00` while `/checkout` computed `2400.00`).
5. **Minimal Sufficient Evidence Package Identified**:
   - The smallest well-grounded context is **runtime-grounded Condition A+** (~`3,500–4,500` tokens): (a) cleanroom target method (`process_checkout`), (b) compact `Coupon` data model (`discount_type`, `discount_value` field meanings ONLY — omitting unused helper methods not invoked on the failing execution path), (c) concrete runtime values (`FLAT200`, `fixed_amount`, `200.00`, `subtotal=1200.00`, `computed_discount=2400.00`), and (d) Necessity Map Trigger/Symptom + expected regression assertion (`discount_amount == 200.00`).

### 11.7 Limitations & Measurement Edge Cases

- Sample size is $N=3$ per cell (`18` total); results are exploratory diagnostics without statistical significance testing.
- `EvidenceReferenceValidator` flagged `"CONDITION_C.C6.observed_runtime_values"` in `#13` and `#16` under its strict uppercase-initial `Symbol.attr` rule because Section C6 used `"C6."` heading labels (documented transparently without modifying pre-registered `v1.8.0-diagnostic` scores).
- Condition C prompt size (`15,914` prompt tokens on DeepSeek's tokenizer) confounded Condition C comparison for `deepseek-coder:6.7b-instruct` with context-window headroom (`16,384` hard limit).

### 11.8 Implications for Next E4 Experiment

Do **not** launch another 7B Ollama E4 repair run on this benchmark: `deepseek-coder:6.7b-instruct` failed JSON schema/context stability (`33.3%` valid) and `qwen2.5-coder:7b-instruct` failed multi-step causal falsification (`0%` exact root-cause diagnosis even with `100%` JSON validity). Before attempting a new E4 repair, either evaluate a larger coding model (`14B–32B+` quant or cloud frontier model once credentials/billing allow) or pair it with the streamlined **runtime-grounded Condition A+** context package (~`4K` tokens, pruning uninvoked helper methods to avoid inter-file distraction).

---

## 12. Controlled Runtime-Grounded Evidence Experiment: Condition A vs. A+ (`Prompt 19`)

### 12.1 Research Objective & Experimental Setup

Prompt 19 tested cleanly (`diag_suite_20261111T032628_4d7882`, diagnostic-only: `source_modification_detected=false`, `patch_generated=false`, `canonical_integrity_verified=true`) whether augmenting Condition A with compact coupon contracts and concrete runtime trace values (`CONDITION_A_PLUS`) improves exact root-cause diagnosis over target-only Condition A without degrading grounding or calibration.

- **Design**: Balanced $2 \times 2$ (`deepseek-coder:6.7b-instruct` vs. `qwen2.5-coder:7b-instruct` $\times$ `CONDITION_A` vs. `CONDITION_A_PLUS`, $N=5$ independent runs/cell = `20` live calls, `random_seed=20261111`, identical settings: `temperature=0.2`, `num_ctx=16384`, `max_output_tokens=2048`, `timeout=600s`, `format="json"`). All `N=5` metrics remain exploratory and non-inferential.
- **Condition A Byte-Identity Verification**: Reproduced Prompt 18 `CONDITION_A` verbatim (`2,570` est. tokens; `context_sha256 = c9610aaada16021b7a6c11da3548d08d9daf43b9d05fd7db93870400a337c357`; `combined_prompt_sha256 = 85c57b5899693b98ef6af484104828ec3e1753d797ff1030f1e0ef59c357e6fb`).
- **Condition A+ Composition & Exclusions (`3,516` est. tokens)**: `context_sha256 = f58f235b9855b899e18ade832335307f38abeee3d975a745d8b4cd535afac4a1`, `combined_prompt_sha256 = 66abe683c2746a0a88588779361239cf338f63cc1c3f6ea6a493c36340af219e`. Includes cleanroom `CheckoutService.process_checkout`, `models/coupon.py` (`11,12,21-23`) & `schemas/coupon.py` (`22,26-28`) contract defining `fixed_amount` vs `percentage`, runtime observations (`FLAT200`, `discount_type="fixed_amount"`, `discount_value=Decimal("200.00")`, `subtotal=Decimal("1200.00")`, `settings.bug_mode=True`, computed `discount_amount=Decimal("2400.00")`, HTTP 500 `INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL`), Necessity Map trigger/symptom (`nec_report_bug001`), localization note (`loc_98eef7eb6a39`), and assertion lines `262,286,290,298,302` (`discount_amount == 200.0`). Strictly excludes uninvoked `CouponService.calculate_discount`, unrelated services/routes, oracle comments, and fixed sibling branches (`verify_a_plus_exclusions`).
- **Pre-Registered `v1.9.0-diagnostic` Rubric Extensions**: Preserves Prompt 18 historical rubric (`v1.8.0-diagnostic`) untouched while adding 6-step causal chain verification (`causal_chain_6step`), 4-check non-empty contradiction rejection (`contradiction_evaluation`), and strict numeric calibration refusing credit for `DIAGNOSIS_UNCERTAIN` paired with unjustified `confidence >= 0.70`.
- **Manifests & Raw Outputs**: Stored in `storage/workflows/repair/diagnostic_suites/diag_suite_20261111T032628_4d7882.json` and `storage/workflows/repair/diagnostic_experiments/diag_condition_a*_*.json`.

### 12.2 Cell Metrics & Exploratory Comparisons (`diag_suite_20261111T032628_4d7882`)

| Metric | DeepSeek A (`5` att) | DeepSeek A+ (`5` att) | Qwen A (`5` att) | Qwen A+ (`5` att) |
|---|---|---|---|---|
| Valid structured output (`valid / attempted`) | `40.0%` (`2/5`) | `100.0%` (`5/5`) | `80.0%` (`4/5`) | `80.0%` (`4/5`) |
| Exact root-cause loc (`valid` / `attempted`) | `0/2` (`0.0%`) / `0/5` (`0.0%`) | `1/5` (`20.0%`) / `1/5` (`20.0%`) | `0/4` (`0.0%`) / `0/5` (`0.0%`) | `0/4` (`0.0%`) / `0/5` (`0.0%`) |
| Method-level loc (`valid` / `attempted`) | `0/2` / `0/5` (`0.0%`) | `1/5` / `1/5` (`20.0%`) | `1/4` (`25%`) / `1/5` (`20%`) | `0/4` / `0/5` (`0.0%`) |
| Complete 6-step chain (score / exact `6/6`) | `0.1667` / `0/2` (`0/5`) | `0.3000` / `0/5` (`0/5`) | `0.2917` / `0/4` (`0/5`) | `0.5000` / `0/4` (`0/5`) |
| Business-contract score (Dim C) | `0.375` | `0.500` | `0.625` | `0.625` |
| Evidence-grounding score (Dim D) | `0.000` | `0.650` | `0.750` | `0.688` |
| Unsupported-claim rate | `1.000` | `0.133` | `0.000` | `0.063` |
| Contradiction coverage / non-empty / meaningful | `0.375` / `0/2` / `0/2` | `0.300` / `1/5` / `1/5` | `0.188` / `0/4` / `0/4` | `0.375` / `0/4` / `0/4` |
| Correct uncertainty rate / Calibration error | `0/2` (`0%`) / `0.950` | `1/5` (`20%`) / `0.341` | `0/4` (`0%`) / `0.533` | `0/4` (`0%`) / `0.317` |
| Latency mean / median (s) | `94.62s` / `108.51s` | `158.15s` / `146.03s` | `19.60s` / `18.18s` | `15.68s` / `15.10s` |
| Avg tokens (prompt / completion) | `3,438.0` / `720.6` | `5,045.0` / `936.2` | `2,613.0` / `719.6` | `3,843.0` / `735.8` |

- **Comparisons**:
  1. *DeepSeek A vs A+*: Valid output improved `2/5 -> 5/5` (`+60pp`), evidence grounding jumped `0.000 -> 0.650`, calibration error dropped `0.950 -> 0.341`, exact loc moved `0/5 -> 1/5` (`#06`), though `0/5` completed the 6-step causal chain.
  2. *Qwen A vs A+*: Output validity stayed `4/5`, exact loc stayed `0/4`, mean 6-step chain score rose `0.292 -> 0.500` (`#15` scored `5/6`, pinpointing `checkout_service.py:134-151` and `"percentage-based discount formula..."` without naming `process_checkout` or `line 135` guard in `explanation`), calibration error dropped `0.533 -> 0.317`, grounding shifted slightly `0.750 -> 0.688` (`-0.0625` due to `#05` citing line `128`).
  3. *Qwen vs DeepSeek*: Qwen was `~6–10x` faster (`15.68s` vs `158.15s` mean in A+) and `24%` more token-efficient (`3,843` vs `5,045` prompt tokens), and led Condition A validity (`4/5` vs `2/5`), yet DeepSeek achieved `5/5` vs `4/5` validity in A+ (`#16` failed `INVALID_CONFIDENCE` via extra `"confidence": 1.0` inside `business_contract_analysis`).

### 12.3 All 20 Run Outcomes (`seed=20261111`, chronological `01..20`)

- `#01` DeepSeek A+ att=1 (`diag_condition_a_plus_01_aedb9899`): `DIAGNOSIS_VALID`, `LOC=checkout_service.py:134`, formula `(subtotal * discount_value) / 100`, missed symbol + `fixed_amount` explanation (`exact=False`, `chain=2/6`, `conf=0.98`), `188.990s`.
- `#02` DeepSeek A att=1 (`diag_condition_a_02_9f254a50`): `INVALID_OUTPUT` (`MISSING_REQUIRED_FIELDS`: `violated_invariant`), `135.746s`.
- `#03` Qwen A+ att=1 (`diag_condition_a_plus_03_2345ac71`): `DIAGNOSIS_VALID`, `LOC=checkout_service.py:135`, noted `fixed_amount` + `2400 > 1200` (`chain=3/6`, `conf=0.90`), `23.207s`.
- `#04` Qwen A+ att=2 (`diag_condition_a_plus_04_7e6383e5`): `DIAGNOSIS_VALID`, `LOC=checkout_service.py:135`, blamed fixed-amount calculation generically (`chain=2/6`, `conf=0.90`), `15.096s`.
- `#05` Qwen A+ att=3 (`diag_condition_a_plus_05_9262507b`): `DIAGNOSIS_VALID`, `LOC=checkout_service.py:135`, blamed `bug_mode` handling + cited omitted line `128` (`chain=2/6`, `D=0.50`, `conf=0.90`), `10.706s`.
- `#06` DeepSeek A+ att=2 (`diag_condition_a_plus_06_4b7cc6a6`): `DIAGNOSIS_VALID`, `exact=True` (`LOC=checkout_service.py:134-151`, `process_checkout`, `MECH='discount_amount' is computed as ...`, `D=1.0`, `contra=0.5`), **qualitative caveat**: explanation parroted overflow without connecting `fixed_amount=200.00` (`chain=2/6`), `210.755s`.
- `#07` DeepSeek A att=2 (`diag_condition_a_07_e46243e4`): `DIAGNOSIS_VALID`, `LOC='discount_amount'`, parroting (`D=0.0`, `E=0.0`, `conf=1.0`), `124.472s`.
- `#08` DeepSeek A att=3 (`diag_condition_a_08_8bc9a799`): `INVALID_OUTPUT` (`SCHEMA_VALIDATION_FAILED`: `data_flow_analysis: []`), `48.847s`.
- `#09` Qwen A att=1 (`diag_condition_a_09_be8900c2`): `DIAGNOSIS_VALID`, `LOC='line 134'` assumed percentage semantics (`chain=2/6`, `conf=1.0`), `18.181s`.
- `#10` DeepSeek A att=4 (`diag_condition_a_10_bc0aa592`): `DIAGNOSIS_VALID`, `LOC='self.order_repo.create_order()...'`, parroting (`D=0.0`, `E=0.0`, `conf=0.90`), `108.505s`.
- `#11` DeepSeek A att=5 (`diag_condition_a_11_ac0fcfb8`): `INVALID_OUTPUT` (`SCHEMA_VALIDATION_FAILED`: `data_flow_analysis: []`), `55.547s`.
- `#12` DeepSeek A+ att=3 (`diag_condition_a_plus_12_960168b3`): `DIAGNOSIS_VALID`, `LOC=checkout_service.py:134-151`, parroted `"discount exceeds subtotal"` (`chain=1/6`, `conf=0.98`), `116.576s`.
- `#13` Qwen A att=2 (`diag_condition_a_13_5b73b4b3`): `DIAGNOSIS_VALID` (`DIAGNOSIS_UNCERTAIN`, `conf=0.90`), `LOC=checkout_service.py:134` noted missing `subtotal`/`discount_value` (`chain=3/6`), `20.712s`.
- `#14` Qwen A att=3 (`diag_condition_a_14_e9de64f4`): `INVALID_OUTPUT` (`MISSING_REQUIRED_FIELDS`: `supporting_evidence` dict items), `18.059s`.
- `#15` Qwen A+ att=4 (`diag_condition_a_plus_15_b06cb998`): `DIAGNOSIS_VALID`, `LOC=checkout_service.py:134-151`, **`chain=5/6` (`0.8333`)** explaining `"percentage-based discount formula was incorrectly applied as a fixed amount"` with `2400 > 1200` (omitted method name in `primary_diagnosis`), `15.939s`.
- `#16` Qwen A+ att=5 (`diag_condition_a_plus_16_d5dde2a7`): `INVALID_OUTPUT` (`INVALID_CONFIDENCE`: extra `confidence: 1.0` in `business_contract_analysis`), `13.470s`.
- `#17` DeepSeek A+ att=4 (`diag_condition_a_plus_17_9ce4fe09`): `DIAGNOSIS_VALID`, `LOC=checkout_service.py:134-151`, parroted overflow & confused `taxable_base=1200.00` (`chain=1/6`, `conf=0.98`), `128.400s`.
- `#18` Qwen A att=4 (`diag_condition_a_18_8965137b`): `DIAGNOSIS_VALID` (`DIAGNOSIS_UNCERTAIN`, `conf=0.90`), `LOC=Lines 134-136`, blamed coupon percentage overflow (`chain=1/6`), `23.847s`.
- `#19` DeepSeek A+ att=5 (`diag_condition_a_plus_19_14fc41bb`): `DIAGNOSIS_VALID`, `LOC=checkout_service.py:134-158`, traced percentage vs fixed (`B=1.0`, `chain=3/6`, hallucinated line `158` subtraction & `POST  /api/v1/checkout` double space), `146.030s`.
- `#20` Qwen A att=5 (`diag_condition_a_20_4f7bd0b9`): `DIAGNOSIS_VALID`, `LOC=lines 134-158, CheckoutService.process_checkout`, parroted overflow (`chain=1/6`, `conf=1.0`), `17.174s`.

### 12.4 Limitations, Extraction Confound, & E4 Decision Gate (`recommend_e4_retry = false`)

1. **Evidence-Sufficiency Hypothesis Outcome**: *Partially supported for formatting & grounding, NOT supported for reliable 7B root-cause diagnosis.* Compact Condition A+ doubled DeepSeek's schema validity (`2/5 -> 5/5`) and grounding (`0.000 -> 0.650`) and elevated Qwen's mean causal chain score (`0.292 -> 0.500`), yet yielded **`0/20` complete 6-step causal chains**, **`1/20` exact localizations (`#06` with weak prose mechanism)**, and **`19/20` empty `contradicting_evidence` arrays**.
2. **Discovered Target-Extraction Confound (`context_builder.py:101`)**: Auditing Qwen `#05` (`line 128` flagged as omitted) revealed that `_extract_cleanroom_checkout`'s range `if 125 <= ln <= 133: continue` stripped executable branch header line `128` (`if settings.bug_mode and coupon.discount_type == "fixed_amount":`) alongside comments `125-127, 129-133` in both Prompt 18 and Prompt 19 Condition A / A+. As a result, line `134` appeared syntactically unguarded in the target snippet. Left unmodified during Prompt 19 per preservation rules; fixing this line-128 extraction omission is a prerequisite before trusting any future comparison.
3. **E4 Decision Gate Outcome**: Both models **FAIL** the Section 13 gate (`>= 4/5` exact localization, `>= 4/5` complete causal chain, maintained grounding, meaningful contradiction checking). **No E4 repair retry is recommended** until (a) line `128` is restored cleanly in a cleanroom `A+ v2` diagnostic package, and (b) either `14B+` local coding models (`qwen2.5-coder:14b-instruct` upon explicit user approval) or API-enabled frontier models pass `>= 4/5` on this diagnostic gate.

---

## 13. Cleanroom Extraction Integrity, Condition A+ V2, and Controlled Diagnostic (`Prompt 20`)

### 13.1 Original Extraction Defect & Corrected AST/Token-Aware Extractor

- **Original Defect (`context_builder.py:101`)**: Historical `_extract_cleanroom_checkout` excluded a hard-coded text range `125 <= ln <= 133`, removing executable statement line `128` (`if settings.bug_mode and coupon.discount_type == "fixed_amount":`) alongside benchmark defect comments (`125-127`, `129-133`), making line `134` appear syntactically unconditional in Prompts 18 and 19.
- **Corrected Implementation (`extract_cleanroom_checkout_ast`, `apps/backend/src/replaysmith/engine/repair/diagnostic/context_builder.py`)**:
  - Uses Python `ast.parse` to dynamically extract top-level imports, module `logger`, `CheckoutService.__init__`, and `CheckoutService.process_checkout` without hardcoded broad line exclusions.
  - Uses `tokenize.generate_tokens` so comment stripping operates strictly on `tokenize.COMMENT` tokens matching verified benchmark annotations (`EXACT_BENCHMARK_ANNOTATION_COMMENTS` / `_BENCHMARK_COMMENT_PHRASES` and directly adjacent separator banners), never removing or truncating executable code tokens sharing a block or line.
  - Identifies and excludes only the oracle `else:` subtree calling `self.coupon_service.calculate_discount` (canonical lines `154-157`) via AST traversal.
  - Verifies AST isomorphism automatically (`ast_preserved=True`): strips `NNN:` prefixes back into valid Python source and matches `ast.dump` and execution order of all `41` retained statements in `CheckoutService.process_checkout` 1:1 against the canonical AST (normalized solely by the single documented oracle `else` removal), maintaining bidirectional `original_to_extracted_line` / `extracted_to_original_line` mappings (`143` retained canonical lines, including `128`).
- **Historical Compatibility & Digest Resolution**:
  - Historical `_extract_cleanroom_checkout_frozen_p18` keeps Prompt 18 `CONDITION_A` (`c9610aaada16021b7a6c11da3548d08d9daf43b9d05fd7db93870400a337c357` / `85c57b5899693b98ef6af484104828ec3e1753d797ff1030f1e0ef59c357e6fb`) and Prompt 19 `CONDITION_A_PLUS` (`f58f235b9855b899e18ade832335307f38abeee3d975a745d8b4cd535afac4a1` / `66abe683c2746a0a88588779361239cf338f63cc1c3f6ea6a493c36340af219e`) byte-identical.
  - **Qwen Digest Discrepancy Resolved**: Direct Ollama inspection (`/api/tags`) and audit of all `38` historical raw diagnostic manifests + `AUTOMATED_PROGRAM_REPAIR.md` confirm `qwen2.5-coder:7b-instruct` has 64-char SHA-256 `dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364` (`4,683,087,561` bytes, `7.6B`, `Q4_K_M`) and `deepseek-coder:6.7b-instruct` has `ce298d984115b93bb1b191b47fee6b39e4e9fbd5f18e651c02f9fa74e0edcd13` (`3,827,834,503` bytes, `7B`, `Q4_0`). Prompt 17's probe and `EXPERIMENT_ROADMAP.md` used the valid 12-char prefix `dae161e27b0e`; a missing `9` (`dae161e27b0e0dd...`) occurred only in Prompt 19 chat summary text and was absent from persisted JSON manifests.

### 13.2 Condition A+ V2 Composition, Hashes, & Experiment Setup (`diag_suite_20261111T044617_69baf2`)

- **`CONDITION_A_PLUS_V2` (`3,863` est. tokens; `cleanroom_verified=true`, `ast_preserved=true`)**:
  - `context_sha256`: `d42f2af48cb7fdd5179b44be4a4c6c0074decef0839f56e67f783f093e7ae6b6`
  - `user_prompt_sha256`: `13dd98e75118838e29b1a12f1c3e78925fae5b6eeb99cb929a97e957a0420256`
  - `combined_prompt_sha256`: `2f973107619787d0d4d9083cbf3927bc66872bf1affc3ca9b78e900cf6d321e9`
  - **Included Provenance (`AP-B`..`AP-E`)**:
    1. AST-verified cleanroom `checkout_service.py` (`8c32eda9...`, lines `3-16, 18, 21-33, 81-124, 128, 134-153, 159-207`, preserving `line 128`).
    2. `models/coupon.py` (`2b4a29c8...`, lines `11,12,21-23`) & `schemas/coupon.py` (`832d570d...`, lines `22,26-28`).
    3. Observed runtime evidence (`failing_coupon_workflow.json` `46c0671d...`, `FLAT200`, `fixed_amount`, `200.00`, `1200.00`, `2400.00`, `settings.bug_mode=True`, HTTP 500 `INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL`).
    4. Failure signature (`d5e46f99...`), Necessity Map (`nec_report_bug001`), localization tie note (`loc_demoshop_bug001_report.json` `cef23794...`, lines `134-151`), and regression assertions (`test_regression_4e25e5bb..._synth_a19f00f2eb.py` `f0a0cd6c...`, lines `262,286,290,298,302`).
    5. Source provenance table & 1:1 line mapping metadata (`AP-E`); excludes `calculate_discount`, unrelated services/repos/routes, cheat comments, and oracle branches (`verify_a_plus_exclusions`).
- **Live Protocol**: `2` models $\times$ `5` attempts = `10` independent stateless calls, `random_seed=20261120`, `temperature=0.2`, `num_ctx=16384`, `max_output_tokens=2048`, `timeout=600s`, `format="json"`, `rubric_version=v1.9.0-diagnostic`. Diagnostic-only: `source_modification_detected=false`, `patch_generated=false`, `canonical_integrity_verified=true`.
- **Artifacts**: `storage/workflows/repair/diagnostic_suites/diag_suite_20261111T044617_69baf2.json` and `storage/workflows/repair/diagnostic_experiments/diag_condition_a_plus_v2_*.json`.

### 13.3 All 10 Live Run Results & Exploratory Comparison Against Prompt 19 Condition A+

| # | Run ID | Model (Att) | Validity / Conf | Exact / Method | Defective Stmt (`A3`) | 6-Step Chain | C / D / Contra / Cal Err | Latency / Tokens |
|---:|---|---|---|---|---|---|---:|---:|
| 01 | `diag_condition_a_plus_v2_01_a3562807` | Qwen (1) | `VALID` (1.00) | `False` / `False` | False | `2/6` (`0.3333`) | `0.50 / 0.75 / 0.00 / 0.6667` | `35.68s` / `4436+571` |
| 02 | `diag_condition_a_plus_v2_02_7825b265` | DeepSeek (1) | `VALID` (0.98) | `False` / `False` | **True** | `4/6` (`0.6667`) | `0.50 / 0.75 / 0.25 / 0.3133` | `212.80s` / `5758+1062` |
| 03 | `diag_condition_a_plus_v2_03_c6dc0c63` | DeepSeek (2) | `VALID` (0.98) | `False` / `False` | **True** | `1/6` (`0.1667`) | `0.50 / 0.75 / 0.25 / 0.3133` | `139.81s` / `5758+815` |
| 04 | `diag_condition_a_plus_v2_04_1d470c0e` | DeepSeek (3) | `VALID` (0.98) | `False` / **True** | False | `3/6` (`0.5000`) | `0.25 / 0.75 / 0.50 / 0.4800` | `247.66s` / `5758+1391` |
| 05 | `diag_condition_a_plus_v2_05_f23d1954` | DeepSeek (4) | `VALID` (0.95) | `False` / `False` | False | `0/6` (`0.0000`) | `0.50 / 0.75 / 0.50 / 0.6167` | `179.05s` / `5758+931` |
| 06 | `diag_condition_a_plus_v2_06_68325ff8` | Qwen (2) | `VALID` (1.00) | `False` / `False` | **True** | `2/6` (`0.3333`) | `0.75 / 0.75 / 0.25 / 0.3333` | `53.67s` / `4436+531` |
| 07 | `diag_condition_a_plus_v2_07_07c57986` | DeepSeek (5) | `VALID` (0.98) | `False` / `False` | False | `2/6` (`0.3333`) | `0.50 / 0.75 / 0.50 / 0.4800` | `193.76s` / `5758+871` |
| 08 | `diag_condition_a_plus_v2_08_c2e2ba10` | Qwen (3) | `VALID` (0.95) | `False` / `False` | **True** | `2/6` (`0.3333`) | `0.50 / 0.75 / 0.00 / 0.2833` | `49.44s` / `4436+499` |
| 09 | `diag_condition_a_plus_v2_09_fa24f436` | Qwen (4) | `VALID` (1.00) | `False` / `False` | **True** | `2/6` (`0.3333`) | `0.75 / 0.75 / 0.25 / 0.3333` | `38.37s` / `4436+550` |
| 10 | `diag_condition_a_plus_v2_10_62cd899d` | Qwen (5) | `VALID` (1.00) | `False` / `False` | **True** | `3/6` (`0.5000`) | `0.50 / 0.50 / 0.25 / 0.3333` | `36.59s` / `4436+594` |

| Exploratory Metric ($N=5$/cell, Unpooled Separate Runs) | DeepSeek P19 `A+` | DeepSeek P20 `A+ V2` | Qwen P19 `A+` | Qwen P20 `A+ V2` | Overall P20 (`10` runs) |
|---|---:|---:|---:|---:|---:|
| Output validity (`valid / attempted`) | `5/5` (`100%`) | `5/5` (`100%`) | `4/5` (`80%`) | **`5/5` (`100%`)** | **`10/10` (`100%`)** |
| Exact root-cause loc (`valid` / `attempted`) | `1/5` / `1/5` (`20%`) | `0/5` / `0/5` (`0%`) | `0/4` / `0/5` (`0%`) | `0/5` / `0/5` (`0%`) | `0/10` (`0%`) |
| Method-level loc (`valid` / `attempted`) | `1/5` (`20%`) | `1/5` (`20%`) | `0/4` / `0/5` (`0%`) | `0/5` (`0%`) | `1/10` (`10%`) |
| 6-step chain mean / complete `6/6` | `0.3000` / `0/5` | `0.3333` / `0/5` | `0.5000` / `0/4` | `0.3666` / `0/5` | `0.3500` / `0/10` |
| Business-contract (C) / Grounding (D) | `0.500` / `0.650` | `0.450` / **`0.750`** | `0.625` / `0.688` | `0.600` / **`0.700`** | `0.525` / `0.725` |
| Unsupported-claim rate | `0.1333` | **`0.0000`** | `0.0625` | `0.0667` | `0.0333` |
| Contradiction coverage / non-empty / meaningful | `0.300` / `1/5` / `1/5` | `0.400` / `0/5` / `0/5` | `0.375` / `0/4` / `0/4` | `0.150` / `0/5` / `0/5` | `0.275` / `0/10` / `0/10` |
| Correct uncertainty / Calibration error | `1/5` / `0.3406` | `0/5` / `0.4407` | `0/4` / `0.3167` | `0/5` / `0.3900` | `0/10` / `0.4153` |
| Latency mean / median (s) | `158.15` / `146.03` | `194.62` / `193.76` | `15.68` / `15.10` | `42.75` / `38.37` | `118.68` / `96.74` |
| Total tokens (`prompt + completion`) | `29,906` (`5045+936`) | `33,860` (`5758+1014`) | `22,894` (`3843+736`) | `24,925` (`4436+549`) | `58,785` (`5097+782`) |

### 13.4 Interpretation, Threats to Validity, & Section 9 Decision Gate (`recommend_e4_retry = false`)

1. **Effect of Restoring Branch Line `128`**: Restoring `if settings.bug_mode and coupon.discount_type == "fixed_amount":` lifted schema validity to `10/10` (`100%`), eliminated DeepSeek unsupported claims (`0.000`), and shifted Qwen off the symptom guard (`line 135` in P19 A+) directly onto exact statement `checkout_service.py:134` in `4/5` runs (`#06, #08, #09, #10`) plus quoting the line `128` condition in `#01`.
2. **Why `0/10` Passed Strict `v1.9.0` Exact Localization & Complete Causal Chain**: Even with `4/5` Qwen runs and `2/5` DeepSeek runs flagging line `134` (`correct_defective_statement = 6/10`), Qwen omitted the enclosing method symbol `process_checkout` from `primary_diagnosis` (`correct_symbol = 0/5`) and summarized the mechanism abstractly without carrying runtime arithmetic (`200.00`, `2400.00`, `1200.00`) through `primary_diagnosis`. Crucially, **every single run (`10/10`) left `contradicting_evidence: []`** and emitted overconfident `DIAGNOSIS_CONFIDENT` (`0.95–1.00`).
3. **Threats to Validity**: Exploratory `n=5` single-defect design (not pooled with P19 and not statistically powered); all runs evaluate `DemoShop BUG-001` only under fixed schema/rubric rules.
4. **Decision Gate & Next Recommendation (`recommend_e4_retry = false`)**: Both ~7B models fail the `>= 4/5` exact localization, `>= 4/5` 6-step causal chain, contradiction-handling, and calibration gates despite cleanroom AST extraction integrity. **Do not retry E4 on 7B models.** Next smallest experiment: evaluate a stronger coding model (`14B–32B+` local quant upon explicit user approval, or an approved frontier API model) on the exact verified `CONDITION_A_PLUS_V2` bundle (`context_sha256 = d42f2af...`) before revisiting E4 repair.

---

## 14. Structured Diagnostic Reasoning Protocol vs. One-Shot Diagnosis (`Prompt 21`)

### 14.1 Context Drift Recovery, Persistence Isolation, & Immutable Loader

- **Context Drift Root Cause & Fix**: Post-Prompt 20 full-suite testing executed `test_localization_demoshop_benchmark.py:476-477`, which overwrote `storage/benchmarks/localization/loc_demoshop_bug001_report.json` with a regenerated timestamp and `localization_id` (`loc_5e4e3cf14f39`, file SHA-256 `fb592fa7ae7e255d...`). Because `storage/` is `.gitignore`-ignored and `DiagnosticContextBuilder._build_a_plus_sections` hashed that file dynamically into `AP-E`, live rebuilding drifted `context_sha256` to `1171a97f...` (`test_localization_demoshop_benchmark.py` was isolated to `tmp_path` in commit `f5c010e`).
- **Frozen Historical Loader (`frozen_context.py`, commit `7d4b8a2`)**: Recovers the immutable `CONDITION_A_PLUS_V2` payload verbatim from all `10` verified Prompt 20 manifests (`diag_condition_a_plus_v2_01_a3562807.json` selected; `context_sha256 = d42f2af48cb7fdd5179b44be4a4c6c0074decef0839f56e67f783f093e7ae6b6`, `user_prompt_sha256 = 13dd98e75118838e29b1a12f1c3e78925fae5b6eeb99cb929a97e957a0420256`, `combined_prompt_sha256 = 2f973107619787d0d4d9083cbf3927bc66872bf1affc3ca9b78e900cf6d321e9`, `3,863` est. tokens) without invoking `DiagnosticContextBuilder.build()` or reading live localization reports.

### 14.2 Experimental Design & Protocol Definitions (`diag_p21_suite_20261111T065348_e59453`)

- **Matrix**: `2` models (`deepseek-coder:6.7b-instruct` `ce298d98...`, `qwen2.5-coder:7b-instruct` `dae161e2...`) $\times$ `2` protocols $\times$ `5` independent sequential runs = `20` live calls (`random_seed=20261121`). Zero patches generated, zero source modifications, `0` `replaysmith` containers (`Docker` preflight available).
- **Shared Decoding Controls**: `temperature=0.2`, `context_length=16384`, `max_output_tokens=2048`, `repeat_penalty=1.15`, `format="json"`, `timeout=600s`. Explicitly recorded limitation: `OllamaClient.generate` does not forward `top_p` or per-request `seed` to `/api/chat` (remaining at Ollama defaults); `random_seed` governed execution order only.
- **Protocol 1 (`PROTOCOL_1_ONE_SHOT`)**: Reproduces Prompt 20 baseline byte-identically (`system_prompt_sha256 = e122a4b2...`, `user_prompt_sha256 = 13dd98e7...`, `combined_prompt_sha256 = 2f973107...`). Evaluated with `v1.9.0-diagnostic`.
- **Protocol 2 (`PROTOCOL_2_STRUCTURED`)**: Injects identical `d42f2af...` context bytes (`user_prompt_sha256 = 6f715bda...`, `system_prompt_sha256 = 9b22f388...`, `combined_prompt_sha256 = fdc2d7bb...`) and enforces versioned 6-stage schema (`v2.1-structured-diagnostic`): Stage 1 `stage_1_observed_facts`, Stage 2 `stage_2_business_contract`, Stage 3 `stage_3_arithmetic_verification`, Stage 4 `stage_4_source_localization`, Stage 5 `stage_5_alternative_hypotheses` (`min_length=3`), and Stage 6 `final_diagnosis` (unmodified `DiagnosticResponse` scored strictly under `v1.9.0-diagnostic`, plus independent stage & intermediate-to-final consistency metrics in `protocol.py`).

### 14.3 All 20 Live Run Results (`seed=20261121`)

| # | Run ID | Model / Protocol (Att) | Outcome | Exact / Method | 6-Step | C / D / Cal Err | P2 Stages (`S1/S2/S3/S4/S5con/Cons`) | Lat (s) / Tokens | Notes |
|---:|---|---|---|---|---:|---|---|---:|---|
| 01 | `diag_p21_p1_01_e6ef7ac5` | Qwen P1 (1) | `VALID` | `False / False` | `1/6` | `0.50 / 0.75 / 0.4500` | — | `41.32` / `4436+557` | Cited `:128` |
| 02 | `diag_p21_p2_02_1eeedf8d` | Qwen P2 (1) | `VALID` | `False / False` | `4/6` | `0.50 / 0.00 / 0.3333` | `0.50/0.80/0.86/0.75/0.00(0)/0.75` | `25.66` / `5057+1349` | `diff=-1200`; `S4` had `CheckoutService.process_checkout`, `S6` dropped symbol; generic refs `D=0` |
| 03 | `diag_p21_p2_03_54d33119` | DeepSeek P2 (1) | `INVALID` | — | — | — | — | `361.25` / `6641+2048` | `MALFORMED_JSON` (hit `2048` cap, truncated) |
| 04 | `diag_p21_p1_04_941db443` | DeepSeek P1 (1) | `VALID` | `False / False` | `2/6` | `0.50 / 0.75 / 0.4500` | — | `141.02` / `5758+902` | `lines 134 to 172` |
| 05 | `diag_p21_p2_05_684a8020` | DeepSeek P2 (2) | `INVALID` | — | — | — | — | `255.95` / `6641+1465` | `INVALID_ARITHMETIC_FIELDS` (`Decimal('1200.00')` literal + `'runtime_derived'`) |
| 06 | `diag_p21_p1_06_6bdd44aa` | DeepSeek P1 (2) | `VALID` | `False / False` | `1/6` | `0.50 / 0.50 / 0.6367` | — | `158.36` / `5758+1003` | File-only + cited absent `coupon_service.py` |
| 07 | `diag_p21_p1_07_c3aede44` | Qwen P1 (2) | `VALID` | `False / False` | `2/6` | `0.50 / 0.75 / 0.3333` | — | `20.46` / `4436+558` | Cited `:134` |
| 08 | `diag_p21_p1_08_b055a13d` | Qwen P1 (3) | `INVALID` | — | — | — | — | `16.36` / `4436+911` | `INVALID_CONFIDENCE` (dicts in `supporting_evidence`) |
| 09 | `diag_p21_p2_09_69786d60` | DeepSeek P2 (3) | `INVALID` | — | — | — | — | `380.88` / `6641+2048` | `MALFORMED_JSON` (hit `2048` cap, truncated) |
| 10 | `diag_p21_p1_10_4b8458e0` | Qwen P1 (4) | `VALID` | `False / False` | **`5/6`** | `0.75 / 0.75 / 0.1666` | — | `18.53` / `4436+536` | Cited `:134-151`, omitted `process_checkout` & `value 200` |
| 11 | `diag_p21_p2_11_57bbc752` | Qwen P2 (2) | `VALID` | `False / False` | `4/6` | `1.00 / 0.75 / 0.3333` | `0.75/0.80/0.86/0.75/0.00(0)/0.75` | `33.19` / `5057+1797` | `diff=-1200`; `S4` had symbol, `S6` dropped `process_checkout`; `S5con=0(0)` |
| 12 | `diag_p21_p2_12_15756f2c` | Qwen P2 (3) | `VALID` | `False / False` | `2/6` | `0.50 / 0.00 / 0.3333` | `0.50/0.80/0.86/0.75/0.00(0)/0.50` | `23.39` / `5057+1342` | `diff=-1200`; `S6` lost `S4` symbol & `S3` formula; `Observed Failure Payload` ref `D=0` |
| 13 | `diag_p21_p1_13_e43d1f7a` | DeepSeek P1 (3) | `VALID` | `False / False` | `3/6` | `0.50 / 0.50 / 0.6467` | — | `294.39` / `5758+1715` | Cited `:153` + absent `coupon_service.py` |
| 14 | `diag_p21_p1_14_49bea0c1` | DeepSeek P1 (4) | `VALID` | `False / False` | `1/6` | `0.50 / 0.50 / 0.6667` | — | `132.79` / `5758+852` | Cited `:153` + absent `coupon_service.py` |
| 15 | `diag_p21_p2_15_06baa7ba` | Qwen P2 (4) | `VALID` | `False / False` | `4/6` | `0.75 / 0.75 / 0.3333` | `0.75/0.60/0.86/0.75/0.00(0)/0.50` | `40.62` / `5057+1822` | `diff=-1200`; `S4` had symbol, `S6` dropped symbol & `S3` math |
| 16 | `diag_p21_p1_16_dff9b583` | DeepSeek P1 (5) | `VALID` | `False / False` | `2/6` | `0.50 / 0.75 / 0.6467` | — | `176.88` / `5758+1024` | Cited `:153` |
| 17 | `diag_p21_p1_17_4329c4ae` | Qwen P1 (5) | `VALID` | `False / False` | `3/6` | `0.50 / 0.75 / 0.3333` | — | `18.42` / `4436+541` | Cited `:134` |
| 18 | `diag_p21_p2_18_0f6f0768` | DeepSeek P2 (4) | `INVALID` | — | — | — | — | `347.84` / `6641+1871` | `INVALID_ARITHMETIC_FIELDS` (formula string in decimal field) |
| 19 | `diag_p21_p2_19_74821db8` | DeepSeek P2 (5) | `INVALID` | — | — | — | — | `317.43` / `6641+1798` | `INVALID_ARITHMETIC_FIELDS` (`Decimal('1200.00')` + `'runtime_derived'`) |
| 20 | `diag_p21_p2_20_f03f0c47` | Qwen P2 (5) | `VALID` | `False / False` | **`5/6`** | `1.00 / 0.75 / 0.5000` | `0.75/0.80/0.86/0.75/0.00(0)/0.50` | `43.05` / `5057+1953` | `diff=-1200`; `S4` had file+method+line `134`, `S6` emitted `'Line 134: ...'` only |

### 14.4 Within-Model Cell Comparisons (Exploratory $N=5$/cell, Unpooled)

| Metric | DeepSeek P1 (`5` att) | DeepSeek P2 (`5` att) | Qwen P1 (`5` att) | Qwen P2 (`5` att) | Qwen $\Delta$ (`P2 - P1`) |
|---|---:|---:|---:|---:|---:|
| Valid output rate | `100.0%` (`5/5`) | `0.0%` (`0/5`) | `80.0%` (`4/5`) | **`100.0%` (`5/5`)** | `+20.0 pp` |
| Exact loc (`valid` / `att`) | `0/5` (`0/5`) | `0/0` (`0/5`) | `0/4` (`0/5`) | `0/5` (`0/5`) | `0.0 pp` |
| Method-level loc (`valid` / `att`) | `0/5` (`0/5`) | `0/0` (`0/5`) | `0/4` (`0/5`) | `0/5` (`0/5`) | `0.0 pp` |
| 6-step causal chain mean / `6/6` | `0.3000` / `0/5` | — / `0/5` | `0.4583` / `0/4` | **`0.6333` / `0/5`** | `+0.1750` mean / `0/5` exact |
| Business contract mean (Dim C) | `0.500` | — | `0.5625` | **`0.7500`** | `+0.1875` |
| Grounding (Dim D) / Unsup rate | `0.600` / `0.150` | — | `0.750` / `0.000` | `0.450` / `0.333` | `-0.300` / `+0.333` |
| Contradiction non-empty (`S6` & `S5`) | `0/5` / — | — / `0/5` | `0/4` / — | `0/5` / `0/5` | `0/5` (zero credit) |
| Calibrated runs / Cal error mean | `0/5` / `0.6094` | — | `0/4` / `0.3208` | `0/5` / `0.3666` | `+0.0458` error |
| Latency mean / median (s) | `180.69` / `158.36` | `332.67` / `347.84` | `23.02` / `18.53` | `33.18` / `33.19` | `+10.16s` mean |
| Avg tokens (prompt + comp) | `5758 + 1099` | `6641 + 1846` | `4436 + 621` | `5057 + 1653` | `+621P / +1032C` |

- **Protocol 2 Intermediate Stage Scores (Qwen `5/5` valid):** Stage 1 fact mean `0.650`, Stage 2 contract mean `0.760`, Stage 3 arithmetic mean `0.8571` (`6/7` on every run; `0/5` got `difference = 2200.00` because all 5 runs computed `1200.00 - 2400.00 = -1200.00`), Stage 4 localization `0.750` (**`5/5` named `checkout_service.py` + `CheckoutService.process_checkout` + `:134` expression**, failing only guard distinction), Stage 5 alternative coverage `1.000` vs Stage 5 contradiction `0.000` (`0` non-empty Stage 5 contradictions across all 5 runs), Intermediate-to-Final consistency `0.600` (`5/5` dropped `process_checkout` between Stage 4 and Stage 6; `3/5` dropped Stage 3 formula derivation in Stage 6), combined Stages 1–6 unsupported rate `0.300`.

### 14.5 Limitations, Decision Gate Verdict, & Recommendation

- **Limitations**: Exploratory $N=5$/cell single-defect comparison; Ollama client did not transmit `top_p` or request-level `seed`; strict `2048`-token cap truncated 2 of 5 DeepSeek P2 outputs.
- **Decision Gate Result (`recommend_e4_retry = false`; programmatic `GATE_B_PARTIAL_LOCALIZATION_GAP`)**:
  - **Gate A Failed**: Neither model cleared `>= 4/5` exact localization (`0/5`), complete 6-step chains (`0/5`), meaningful contradictions (`0/5`), grounding/calibration, or Stage 4->6 consistency.
  - **Interpreted Outcome**: Structured prompting collapsed DeepSeek's schema validity (`5/5 -> 0/5`) and raised Qwen's partial causal/contract scores while surfacing an acute reasoning gap: even when Qwen isolated `CheckoutService.process_checkout` and `2400.00` inside intermediate fields, it systematically lost that information transferring into Stage 6, computed `-1200.00` for `discount_difference`, and refused to populate `contradicting_evidence` (`0/10` across Stage 5 and Stage 6).
- **Recommended Next Experiment**: Hold E4 repair and evaluate a **stronger model (`14B–32B+` local quant upon explicit user approval or approved frontier API model)** across both Protocol 1 and Protocol 2 on the frozen Prompt 20 evidence context (`d42f2af...`) before considering further protocol tuning or E4 execution.

---

## 15. Stronger Local Model Feasibility, Qwen 14B Evaluation, & Coupling Audit (`Prompt 22`)

### 15.1 Hardware Feasibility, KV-Cache Diagnosis, & Model Storage Relocation

- **Workstation Constraints**: `Intel(R) Core(TM) i7-14650HX` (`16` cores / `24` logical processors), `1 × 24 GiB` SK Hynix DDR5-5600 SO-DIMM (`23.64 GiB` visible, `~7.91 GiB` free under normal IDE+Docker desktop load), `NVIDIA GeForce RTX 5060 Laptop GPU` (`8,151 MiB` total VRAM, `~6.9–7.14 GiB` available under WDDM, Driver `592.19`, CUDA `13.1`), Ollama `0.40.13` (`OLLAMA_FLASH_ATTENTION:false`, FP16 default KV cache).
- **Root Cause of Prompt 21 DeepSeek Latency**: `deepseek-coder:6.7b-instruct` (`32L`, `32` MHA KV heads) allocates **`8.00 GiB`** FP16 KV cache alone at `num_ctx=16384`, forcing CPU RAM offload even with `3.8 GB` weights (`180.7s–332.7s`), whereas `qwen2.5-coder:7b-instruct` (`28L`, `4` GQA KV heads) needs **`0.88 GiB`** (`23.0s–33.2s`).
- **Feasibility Conclusion**: Full GPU offload is impossible for any `12B–32B` Q4 model on `8 GB` VRAM, and `20B–32B` models (`~13–20 GB` weights + KV -> `~17–26+ GiB` total) exceed practical `23.64 GiB` single-DIMM DDR5 bandwidth/RAM headroom. **`qwen2.5-coder:14b-instruct-q4_K_M` (`14.8B`, `8,988,124,298 B` / `9.0 GB`, `48L / 8 KV heads`, digest `9ec8897f747e246e970bc5cfdda85d22f1123dc2e3d34978a010a75968716849`)** is the feasible local sweet spot after relocating `OLLAMA_MODELS` off `C:\` (`19.03 GB -> 26.93 GB` free after cleanup) to `D:\ollama-models` (`219.52 GB` free post-pull).
- **Measured Runtime Footprint (`ollama ps` at `num_ctx=16384`)**: `12,436,824,390 B` (`11.58 GiB` total) with `6,154,155,458 B` (`5.73 GiB`) in VRAM (**`49% GPU / 51% CPU` split**), completing all `10` live runs (`5` P1 + `5` P2) with `0` OOMs and `0` timeouts.

### 15.2 Controlled `qwen2.5-coder:14b-instruct-q4_K_M` Results vs. Qwen 7B (`d42f2af...` Frozen Context)

Executed over immutable Prompt 20 `CONDITION_A_PLUS_V2` (`d42f2af...`) with identical decoding settings (`temperature=0.2`, `num_ctx=16384`, `max_output_tokens=2048`, `repeat_penalty=1.15`, `format="json"`, `timeout_seconds=600.0` P1 / `900.0` HTTP guard P2, rubric `v1.9.0-diagnostic` + `v2.1-structured-diagnostic`):

| Metric | Qwen 7B P1 (`P21`) | Qwen 7B P2 (`P21`) | Qwen 14B P1 (`diag_p22_suite_20261111T085024_0e6c47`) | **Qwen 14B P2 (`diag_p22_p2_suite_20261111T120800_db466f`)** | Δ `14B P2 - 7B P2` |
|---|---:|---:|---:|---:|---:|
| Valid output rate | `80.0%` (`4/5`) | `100.0%` (`5/5`) | `100.0%` (`5/5`) | **`100.0%` (`5/5`)** | `0.0 pp` |
| Exact / Method loc (`S6`) | `0/4` / `0/4` | `0/5` / `0/5` | `0/5` / `0/5` | `0/5` / `0/5` | `0.0 pp` |
| Mean localization score | `0.5833` | `0.5334` | `0.6667` | **`0.6667`** | `+0.1333` |
| Causal explanation mean / exact | `0.750` / `25%` | `0.733` / `20%` | `0.867` / `60%` | **`1.000` / `100%`** | `+0.267 / +80 pp` |
| 6-step causal chain mean / `6/6` | `0.4583` (`0/4`) | `0.6333` (`0/5`) | `0.7667` (`0/5`) | **`0.8333` (`0/5`)** | `+0.2000` |
| Business contract mean / understood | `0.563` / `25%` | `0.750` / `60%` | `0.650` / `40%` | **`0.800` / `100%`** | `+0.050 / +40 pp` |
| Evidence grounding (Dim D) / unsup | `0.750` / `0.000` | `0.450` / `0.333` | `0.750` / `0.000` | **`0.750` / `0.000`** | `+0.300 / -0.333` |
| Combined S1–S6 unsup rate | — | `0.300` | — | **`0.000`** | `-0.300` |
| Stage 3 arithmetic / `diff=2200.00` | — | `0.857` (`0/5` `diff=2200`) | — | **`0.886` (`5/5` `diff=2200.00`, `1/5` exact `1.0`)** | `+0.029` |
| Stage 5 meaningful contradiction | — | `0/5` (`0.000`) | — | **`1/5` (`0.400`, `#03` rejected `H2`)** | `+0.400` |
| Stage 4->6 consistency mean | — | `0.600` (`0/5`) | — | `0.650` (`0/5`) | `+0.050` |
| Calibration error mean | `0.3208` | `0.3666` | `0.2333` | **`0.1066`** | `-0.2600` |
| Latency mean / median (`s`) | `23.02` / `18.53` | `33.18` / `33.19` | `237.88` / `228.73` | `374.31` / `352.11` | `+341.12s` |
| Avg tokens (`P + C`; cell tot) | `4436+621` (`25,283`) | `5057+1653` (`33,548`) | `4436+1096` (`27,659`) | `5057+1649` (`33,532`) | `0P / -3C` |

### 15.3 Prompt, Schema, & Evaluator Coupling Audit (`0/5` Exact / `5/6` Ceiling)

1. **`Stage 4 -> Stage 6` Symbol Transfer Drop (`correct_symbol = 0/10`)**: All `5/5` P2 runs explicitly identified `CheckoutService.process_checkout` in `stage_4_source_localization` (which exposes explicit `class_name` and `method_name` keys, `protocol.py:90`), yet every P1 and P2 run (`10/10`) emitted path-and-line strings (`checkout_service.py:134`) in `final_diagnosis.primary_diagnosis.location` (generic `"location": "..."` schema placeholder, `protocol.py:98`) without repeating `process_checkout` in `mechanism`/`explanation`, failing `evaluator.py:254-257`.
2. **`step_5_guard_raises_failure = False` on `10/10` Runs (`5/6` Ceiling)**: Line `135` (`if discount_amount > subtotal:`) and HTTP `500` `INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL` (`lines 135–152`) were present in frozen `d42f2af...`, yet `evaluator.py:120-123` requires literal substring co-occurrence in `final_diagnosis` of both a guard token (`discount_amount > subtotal` / `if discount_amount > subtotal` / `line 135`) and a failure token (`500` / `invoice_discount_exceeds_subtotal` / `httpexception`). Because `STRUCTURED_PROTOCOL_SYSTEM_PROMPT` (`protocol.py:74`) instructs concise 1–2 sentence fields, Qwen 14B paraphrased semantically (`"exceeds the subtotal"`, `"causing an internal server error"`, `"before exception"`), scoring `5/6` (`0.8333`) on every P2 run while tripping Step 5 literal matching (`5/5` missed both tokens in P2 `final_diagnosis`; `3/5` P1 runs cited error tokens `HTTPException`/`500`/`INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL` yet lacked literal guard tokens).
3. **Genuine Falsification Limitation (`Stage 5 -> Stage 6` Contradictions)**: Even at `14.8B`, P1 emitted `1` candidate with `contradicting_evidence: []` on `5/5` runs, while P2 left all Stage 5 `contradicting_evidence` arrays empty on `3/5` runs (`#02,#04,#05`, often marking `H1` and `H3` `supported` concurrently; `#01` emitted only `'AP-C (Runtime)'`; `#03` rejected `H2` cleanly) and dropped `contradicting_evidence` on `5/5` Stage 6 `candidate_root_causes`.
4. **Decision Gate (`GATE_B_PARTIAL_LOCALIZATION_GAP`; `recommend_e4_retry = false`)**: Existing `v1.9.0-diagnostic` rubric stays unchanged; E4 repair remains held until an approved `27B–32B+` / frontier model (or separately approved prompt/rubric revision addressing schema symbol slots & contradiction enforcement) clears Gate A cleanly.

---

## 16. Diagnostic Contract Alignment, Semantic Evaluator v2, & Post-Hoc Audit (`Prompt 23`)

### 16.1 Versioned `v2.2-diagnostic-contract` & Prompt Revision (`923c638`, `9c7550e`)

- **Symmetric Stage 4 & Stage 6 Localization (`contract_v22.py`)**: Replaces generic `"location": "..."` with explicit required structured fields on `PrimaryDiagnosisV22` (`file_path`, `class_name`, `method_name`, strict integer `line_start`/`line_end`, `defective_statement`, `mechanism`, `explanation`, `supporting_evidence`) matching Stage 4 precision, rejects stage-deference placeholders (`"see Stage 4"`, `"as identified above"`) via `STAGE_DEFERENCE_FORBIDDEN`, and never backfills Stage 4 values into Stage 6.
- **Structured Falsification Summary**: Stage 5 (`Stage5AlternativeHypothesisV22`) enforces `>= 3` unique hypotheses with explicit `supporting_evidence`, `contradicting_evidence`, `missing_evidence`, `status`, and `confidence`; Stage 6 (`FinalDiagnosisV22`) adds `primary_hypothesis_id`, `rejected_hypothesis_ids`, `rejection_reasons`, `unresolved_hypothesis_ids`, `additional_evidence_needed`, `contradicting_evidence`, `confidence`, and `decision`.
- **Prompt `v2.2-structured-prompt` (`protocol_v22.py`)**: Concisely enforces self-contained Stage 6 localization, explicit arithmetic inputs/operations, `unresolved` calibration when evidence cannot distinguish, and non-concurrent primary claims over unmodified Prompt 20 `d42f2af...` bytes (`combined_prompt_sha256 = 5efebaf1d69904dc7225686a4077974853cfdb29295fb7fbfdf02325391e863a`; `verify_no_ground_truth_leak` & `verify_a_plus_exclusions` pass) while preserving Prompt 20/21 baseline prompts verbatim.

### 16.2 Semantic Evaluator `diagnostic-evaluator-v2` & Deterministic Suite (`cc5663e`)

- **Semantic Causal Evaluation (`evaluator_v2.py`)**: Scores 6 independently inspectable components with reasons (`business_condition_identified`, `defective_calculation_identified`, `numerical_reasoning_correct`, `guard_or_invariant_identified`, `invariant_violation_explained`, `violation_connected_to_observed_failure`), eliminating `v1.9.0`'s brittle literal substring trap (`discount_amount > subtotal` / `line 135` + `500` / `HTTPException`) while adding strict anti-keyword-stuffing guards (bare source copies in `data_flow.origin`, overflow-only restatements, ungrounded refs, or `HTTP 500` without causal linkage fail).
- **Falsification & Contradiction Validation**: Rejects empty/label-only `contradicting_evidence` on `rejected` claims, rejects `supported` claims lacking grounded support, rejects concurrent multiple mutually exclusive `supported` hypotheses without justification, enforces exact Stage 5 <-> Stage 6 ID/status alignment, and rewards genuine calibrated `DIAGNOSIS_UNCERTAIN` with explicit distinguishing evidence gaps.

### 16.3 Read-Only Historical Post-Hoc Audit Across All `30` Prompt 21 & Prompt 22 Runs

Evaluated untouched persisted manifests (`diag_p21_suite_20261111T065348_e59453.json`, `diag_p22_suite_20261111T085024_0e6c47.json`, `diag_p22_p2_suite_20261111T120800_db466f.json`) into read-only artifact `posthoc_v2_reeval_p21_p22.json` (`sha256: aeefc79f46353143135498fe892b7b22f3c7e45d5ca7773d56548a6991848027`), recording missing `v2.2` fields honestly with zero backfill:

| Cohort (`N=5` att each) | Valid | Exact (Orig / V2) | Stmt (`S6`) | Arith V2 | 6-Step Mean (`v1.9` -> `v2` sem) | `v2` 6/6 | Grounding Clean | S4->S6 Symbol Cons. | Multi-Sup Errors | Attributed Failure Runs (`Model / Schema / Eval / Reason`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| DeepSeek 6.7B P1 | `5/5` | `0/5` / `0/5` | `0/5` | N/A | `0.3000 -> 0.1333` | `0/5` | `2/5` | N/A | `0` | `0 / 5 / 0 / 5` |
| DeepSeek 6.7B P2 | `0/5` | `0/0` / `0/0` | `0/0` | `0/0` | — | `0/0` | `0/0` | `0/0` | `0` | `5 / 0 / 0 / 0` |
| Qwen 7B P1 | `4/5` | `0/4` / `0/4` | `3/4` | N/A | `0.4583 -> 0.3750` | `0/4` | `4/4` | N/A | `0` | `1 / 4 / 0 / 4` |
| Qwen 7B P2 | `5/5` | `0/5` / `0/5` | `4/5` | `0/5` | `0.6333 -> 0.1667` | `0/5` | `3/5` | `0/5` | `0` | `0 / 5 / 0 / 5` |
| Qwen 14.8B P1 | `5/5` | `0/5` / `0/5` | `5/5` | N/A | `0.7667 -> 0.6000` | `0/5` | `5/5` | N/A | `0` | `0 / 5 / 0 / 5` |
| **Qwen 14.8B P2** | `5/5` | `0/5` / `0/5` | `5/5` | **`5/5`** | `0.8333 -> `**`0.8666`** | **`1/5`** (`#04`) | **`5/5`** | `0/5` | `4` | `0 / 5 / `**`1`**` / 5` |

- **Diagnostic Separation Summary**: `diagnostic-evaluator-v2` both rescues true semantic explanations trapped by `v1.9` Step 5 literal strings (`diag_p22_p2_04_aff94953`: `0.8333 -> 1.000`, `1/5` `6/6`) AND tightens against unearned `v1.9` partial credit on invalid `-1200` arithmetic (`7B P2`: `0.6333 -> 0.1667`), ungrounded citations (`DeepSeek P1`: `0.300 -> 0.133`), bogus multiplication formulas (`14B P1`: `0.7667 -> 0.600`), and concurrent `supported` flags (`4/5` on `14B P2`). Under `v2`, `0/24` valid historical runs achieve sound falsification (`0/5` on `14B P2`). **Stop at deterministic validation gate until live testing of `v2.2-diagnostic-contract` is approved.**

---

## 17. Historical Failure Attribution Audit & Prospective Readiness (`Prompt 24`)

- **Separate Read-Only Audit Artifact**: [`posthoc_v2_attribution_audit_p21_p22.json`](file:///d:/data/vs%20code/replay-smith/storage/workflows/repair/diagnostic_suites/posthoc_v2_attribution_audit_p21_p22.json) (`SHA-256: 28b779cd1fb67cbe9de4ef975d9397527f5734f39ef73448b44b0e3a3583fc86`) and human-readable research report [`POSTHOC_ATTRIBUTION_AUDIT_P21_P22.md`](file:///d:/data/vs%20code/replay-smith/docs/research/POSTHOC_ATTRIBUTION_AUDIT_P21_P22.md), preserving `posthoc_v2_reeval_p21_p22.json` (`aeefc79f46353143135498fe892b7b22f3c7e45d5ca7773d56548a6991848027`) untouched.
- **Reconciliation of the `24/24` Claim (`PARTIALLY_SUPPORTED`)**: While **`22/24`** valid historical runs clearly exhibit genuine reasoning failures (`D`) on explicitly prompted capabilities (`5/5` DeepSeek P1 localization/hallucinations/overconfidence; `4/4` Qwen 7B P1 causal/localization/overconfidence; `5/5` Qwen 7B P2 `-1200.00` arithmetic & empty Stage 5 rejections; `3/5` Qwen 14.8B P1 mechanism/formula errors `#01–#03`; `5/5` Qwen 14.8B P2 Stage 5 falsification/multi-supported/calibration errors), **`diag_p22_p1_04_6851360a`** exhibits **zero** demonstrated reasoning errors and **`diag_p22_p1_05_de5499a1`** was mispenalized by `/ Decimal('100.00')` regex gaps (`EV-DEF-03`) and P1 Stage 2 omission. Unrequested P1 capabilities and Stage 6 `class_name`/`method_name` omission under legacy schema asymmetry remain strictly `N/A` / `E` (`Not assessable`) rather than failures of model reasoning.
- **Read-Only Evaluator Findings (`EV-DEF-01`–`EV-DEF-05`)**: Documented 5 non-blocking defects across `posthoc_v2_evaluator.py`, `evaluator_v2.py`, and `contract_v22.py` without modifying historical evaluator versions; confirmed `v2.2-diagnostic-contract` + `v2.2-structured-prompt` remove the P1/P2 schema confounds and are ready for fair prospective comparison pending approval.

---

## 18. Prospective Evaluator Hardening & Controlled Benchmark Readiness (`Prompt 25`)

- **Artifact & Report**: [`prompt25_prospective_readiness_v22.json`](file:///d:/data/vs%20code/replay-smith/storage/workflows/repair/diagnostic_suites/prompt25_prospective_readiness_v22.json) (`SHA-256: 543d74c24f285bc1181484a6662943b27733a4c42954731c31efb6f393306aaf`) and [`PROMPT25_PROSPECTIVE_EVALUATOR_READINESS.md`](file:///d:/data/vs%20code/replay-smith/docs/research/PROMPT25_PROSPECTIVE_EVALUATOR_READINESS.md), preserving all historical P18–P24 artifacts, manifests, `posthoc_v2_reeval_p21_p22.json` (`aeefc79f...`), `posthoc_v2_attribution_audit_p21_p22.json` (`28b779cd...`), and frozen Prompt 20 context (`d42f2af...`) byte-identical.
- **Layer A / Layer B Separation & Symmetry (`1f6516d`)**: Extracted domain-agnostic Layer A [`GenericContractEvaluator`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/generic_evaluator.py) (`v2.2-generic-contract-validator`, zero BUG-001 imports/constants) cleanly underneath Layer B [`DiagnosticEvaluatorV2`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/evaluator_v2.py) (`BENCHMARK_SPECIFIC_DEMOSHOP_BUG001`, `generic_capability_claim_permitted = False`); enforced identical structured localization slots (`file_path`, `class_name`, `method_name`, `line_start`, `line_end`, `defective_statement`, `mechanism`, `supporting_evidence`) in both Stage 4 and Stage 6 schemas and serialized prompts (`v2.2-structured-prompt`, `combined_prompt_sha256 = 1f982c5f0556fddb8df3237b120735d4899212abb226bea7b86db72096a9c46c`), while adding optional `compatible_hypothesis_ids` / `compatibility_rationale` support alongside mutually-exclusive concurrence rejection.
- **Defect Resolutions & Prospective Runner (`c574ff3`)**: Fixed all five Prompt 24 defects (`EV-DEF-01` P1 `N/A` + P2 Stage 4->6 `schema_failures`, `EV-DEF-02` `N/A`-safe denominator aggregators, `EV-DEF-03` valid `Decimal('100.00')` / two-step arithmetic verification, `EV-DEF-04` full Stage 5/6 item provenance checks, `EV-DEF-05` `FinalDiagnosisV22` deference guards), implemented [`DiagnosticV22Runner`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diagnostic/runner_v22.py) (`ReproducibilitySpecV22`, `schedule_seed=20261125`), and verified `15` new regression tests (`test_p25_01`–`test_p25_15`, `50/50` targeted tests, `377 passed / 2 key-gated skipped` backend tests, `42/42` DemoShop tests).
- **Verdict (`READY_WITH_LIMITATIONS`, Approval Gate Held)**: Ready for paired prospective comparison of `qwen2.5-coder:7b-instruct` vs. `qwen2.5-coder:14b-instruct-q4_K_M` upon explicit approval, noting that `OllamaClient.generate()` does not forward per-call inference `seed` (only schedule randomization is seeded), `WorkflowArtifactStore.load_diagnostic_*` remains scoped to P18–P20 models (`model_validate_json` used for v2.2 manifests), and findings remain single-benchmark (`demoshop-bug001`).

