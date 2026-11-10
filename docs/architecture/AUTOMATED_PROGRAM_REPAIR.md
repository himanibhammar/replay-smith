# Automated Program Repair (APR) Architecture

## 1. System Overview

The **Automated Program Repair (APR) Engine** in ReplaySmith automates the evidence-grounded investigation, structured hypothesis formation, multi-candidate patch generation, independent review, and Docker-validated repair of production defects.

Rather than relying on one-shot diff generation from basic test failures, ReplaySmith implements an **Evidence-Grounded Multi-Model Autonomous Repair Framework** that leverages the complete causal intelligence gathered by preceding subsystems:

1. **ReplayDD**: $1$-minimal interaction workflow isolating the failure.
2. **Necessity Map**: Categorized interaction roles (`TRIGGER`, `SETUP`, `NOISE`, `SYMPTOM`, `UNCLEAR`).
3. **Regression Test Synthesis**: Standalone, executable `pytest` test artifact enforcing financial business invariants with verified SHA-256 integrity.
4. **Fault Localization**: Spectrum-based Ochiai suspiciousness ranking, tie-group equivalence classes, and dual-dimension audit grades (Spectrum Adequacy & Localization Discrimination).
5. **Repository Intelligence**: Python AST analysis, symbol indexing, callers/callees graphs, related data models, and budgeted context retrieval.
6. **Multi-Model Provider Architecture**: Primary Gemini (via official Google Gen AI SDK) and Secondary Qwen (via local Ollama inference) sharing a unified, provider-independent interface.
7. **Independent Patch Review**: Multi-criterion verification evaluating root-cause resolution, minimality, security, and test integrity.
8. **Restricted Docker Execution Sandbox**: Non-root, unprivileged execution environment with dropped capabilities, process quotas, and read-only source code mounting.
9. **Controlled Research Experiment Framework (E1–E4)**: Standardized experimental configurations isolating the contributions of repository awareness, iterative feedback, independent review, and multi-candidate selection.

```mermaid
flowchart TD
    subgraph Evidence["Upstream ReplaySmith Evidence"]
        E1["ReplayDD Minimized Sequence"]
        E2["Necessity Map Interaction Roles"]
        E3["Synthesized Regression Test (SHA-256)"]
        E4["Fault Localization (Ochiai + Tie Groups)"]
    end

    subgraph Intelligence["Repository Intelligence & Budgeting"]
        R1["Python AST Analyzer (Symbols & Relations)"]
        R2["Repository Indexer (Callers, Callees, Models)"]
        R3["Context Retriever & Token Budget Manager"]
        E1 & E2 & E3 & E4 --> R3
        R1 --> R2 --> R3
    end

    subgraph Reasoning["Evidence-Grounded Reasoning"]
        R3 --> H1["RepairHypothesis (Observed vs Inferred)"]
        H1 --> P1["RepairPlan (Scope, Regressions, Gates)"]
    end

    subgraph Providers["Multi-Model Provider Engine"]
        PR1["Gemini API (google-genai SDK, Primary)"]
        PR2["Qwen 2.5 Coder (Ollama Local, Secondary)"]
        PR3["Mock Provider (Deterministic Tests)"]
        P1 --> PR1 & PR2 & PR3
    end

    subgraph ReviewAndSelection["Independent Review & Selection"]
        PR1 & PR2 & PR3 --> REV["PatchReviewer (9 Verification Criteria)"]
        REV --> SEL["CandidateSelector (Evidence Scoring Rubric)"]
    end

    subgraph Validation["Restricted Docker Execution Sandbox"]
        SEL --> DS["DockerExecutionSandbox (Non-Root, Cap-Drop ALL)"]
        DS --> V1["Stage 1: Syntax & AST Verification"]
        DS --> V2["Stage 2: Exact Synthesized Regression Test"]
        DS --> V3["Stage 3: Target Application Existing Test Suite"]
        DS --> V4["Stage 4: Business Invariant Verification"]
    end

    subgraph Reporting["Reproducible Lineage & Metrics"]
        V4 --> MAN["ExperimentManifest (JSON Lineage)"]
        MAN --> MET["14 Quantitative Research Metrics"]
    end
```

---

## 2. Multi-Model Provider Architecture: Gemini & Qwen

The provider subsystem isolates model-specific communication protocols while exposing uniform reasoning capabilities to the repair engine:

### 2.1 Common Provider Interface
All providers implement the `LLMClient` interface:
- `generate(messages, tools, temperature, max_tokens, response_format) -> LLMResponse`
- `generate_structured(messages, schema, temperature, max_tokens) -> LLMResponse`
- `request_tool_calls(messages, tools, temperature) -> LLMResponse`
- `submit_tool_results(messages, tools, temperature) -> LLMResponse`
- `get_model_info() -> Dict[str, Any]`
- `health_check() -> HealthCheckResult`

Every response carries an explicit provenance label:
- `LIVE_GEMINI`: Live API response via official Google Gen AI SDK.
- `LIVE_DEEPSEEK`: Live local inference response via Ollama server running DeepSeek Coder (`deepseek-coder:6.7b-instruct`).
- `LIVE_QWEN`: Live local inference response via Ollama server running Qwen Coder (`qwen2.5-coder:7b-instruct`).
- `LIVE_OLLAMA`: Live local inference response via Ollama server running other local models.
- `MOCK_PROVIDER`: Deterministic offline fixture response for test suites.
- `OPENAI_COMPATIBLE`: OpenAI or compatible gateway response.

### 2.2 Primary Provider: Google Gemini API
- **SDK**: Official `google-genai` Python SDK (`from google import genai`).
- **Configuration**:
  ```env
  REPAIR_PROVIDER=gemini
  GEMINI_API_KEY=...
  GEMINI_MODEL=gemini-2.5-flash
  GEMINI_TEMPERATURE=0.2
  GEMINI_MAX_OUTPUT_TOKENS=4096
  ```
- **Features**: Multi-turn conversation history, native function declaration and tool calls, schema-constrained structured output (`response_mime_type="application/json"`), latency tracking, token usage tracking (`usage_metadata`), and automatic exponential backoff on HTTP 429/5xx.
- **Security & Secret Redaction**: Automatic scrubbing of Bearer tokens, Gemini keys (`AQ....`), OpenAI keys (`sk-...`), and passwords from logs, error messages, and prompt contexts.
- **Fail-Safe Policy**: If project billing or permissions block access (`403 PERMISSION_DENIED`), health checks report `status=BLOCKED` with full transparent diagnostic reasons. It never fabricates completions.

### 2.3 Local Inference Providers via Ollama (DeepSeek Coder & Qwen)
- **Primary Local Model**: `deepseek-coder:6.7b-instruct` (Prompt 14 verified local engine).
- **Secondary Local Model**: `qwen2.5-coder:7b-instruct` (Prompt 13 design target).
- **Target Hardware**: Dedicated local inference on NVIDIA GeForce RTX 5060 Laptop GPU (8GB VRAM / 24GB system RAM).
- **Configuration**:
  ```env
  REPAIR_OLLAMA_ENABLED=true
  REPAIR_OLLAMA_BASE_URL=http://localhost:11434
  REPAIR_DEEPSEEK_MODEL=deepseek-coder:6.7b-instruct
  REPAIR_OLLAMA_CONTEXT_LENGTH=16384
  REPAIR_OLLAMA_TEMPERATURE=0.2
  ```
- **Inference Stability & Repetition Penalty**:
  - `repeat_penalty: 1.15`: Mitigates low-temperature token looping in multi-turn repair conversations.
  - `num_predict: 1024`: Bounds maximum generated tokens per patch proposal.
  - `timeout_seconds: 600.0`: Accommodates generation latency for 7B models on consumer GPUs.
- **Iterative Feedback Window Management**:
  - Multi-turn repair loops prune past intermediate diff proposals, preserving only the initial system context, the base evidence, and the most recent diagnostic traceback.
  - This bounds active conversation history to ~4k tokens, preventing context saturation and Ollama HTTP 500 token repeat limit aborts.
- **Readiness Probing**:
  - Connects to `GET /api/tags`.
  - Inspects downloaded models on the Ollama instance.
  - If Ollama is active but the configured model is absent, reports `status=BLOCKED` (`MODEL_UNAVAILABLE`).
  - **Safety Policy**: Automatic background model downloads are strictly prohibited without explicit user instruction.

---

## 3. Repository-Aware Code Understanding

The `repository_intelligence` package extracts repository structure using Python AST analysis, avoiding token budget exhaustion while delivering essential context:

### 3.1 Static AST Symbol Extraction & Relationship Mapping
`PythonASTAnalyzer` and `RepositoryIndexer` traverse the target repository to construct:
- **Symbol Definitions**: Classes, functions, methods, global variables, and test functions with exact 1-indexed line spans, signatures, docstrings, and decorators.
- **Structural Relationships**:
  - `CALLS`: Inferred function-to-function invocations.
  - `IMPORTS`: Module and symbol imports.
  - `USES_CLASS`: Instantiations and attribute references.
  - `INHERITS_FROM`: Class inheritance hierarchies.
  - `EXERCISES_TEST`: Tests referencing production symbols.
- **Provenance Distinction**: Statically inferred relationships are explicitly tagged `STATIC_AST` to prevent confusion with `RUNTIME_OBSERVED` execution spectra.

### 3.2 Ranked Context Retrieval & Token Budget Management
`ContextRetriever` collects evidence across 10 structured categories:
1. Suspicious function enclosing target line (Relevance: 1.0).
2. Containing class providing state and helper methods (Relevance: 0.9).
3. Relevant callers in API or route layer (Relevance: 0.8).
4. Relevant callees invoked within target function (Relevance: 0.8).
5. Related data models (e.g. `Cart`, `Coupon`, `Order`) (Relevance: 0.75).
6. Relevant configuration / constants (Relevance: 0.7).
7. Related existing tests (Relevance: 0.7).
8. Project dependency definitions (`pyproject.toml`) (Relevance: 0.6).
9. Upstream failure telemetry & ReplayDD sequence (Relevance: 0.95).
10. Synthesized financial business invariants (Relevance: 0.98).

**Budgeting Policy**:
- Configurable ceiling (default 4000 tokens).
- Overlapping line ranges in the same file are deduplicated, and full-body containing-class dumps are replaced by compact class skeletons (`_build_class_skeleton`).
- Direct callee relationships (`SymbolRelationship`) are sorted by line proximity to the suspicious fault location before inclusion.
- Explicit structured source anchors (`EXACT_SOURCE_ANCHOR`, `AnchoredSourceContext`) and `IMPORT_CONTEXT` are attached alongside SHA-256 baseline file snapshots (`baseline_snapshots`) for stale-edit protection.
- Items are included in descending relevance order until budget is reached.
- If items are omitted, `truncated=True` is recorded with an explicit warning note.

### 3.3 Structured Source-Edit Protocol & Deterministic Materialization (`edits.py`)
Instead of requiring LLMs to emit fragile unified-diff hunk headers (`@@ -a,b +c,d @@`) directly, Prompt 15 introduced an alternative structured source-edit path in `apps/backend/src/replaysmith/engine/repair/edits.py`:
- **Response Schema (`StructuredRepairResponse`)**: Captures `hypothesis`, `repair_plan`, and bounded `StructuredEdit` operations (`EditOperationType`: `replace_exact`, `insert_after_exact`, `delete_exact`).
- **Response Parsing (`StructuredResponseParser`)**: Parses and validates structured JSON edit responses into typed `StructuredEdit` records, preserving `structured_edits`, `structured_edits_sha256`, and `edit_audit_records` on `PatchCandidate`.
- **Target & Anchor Validation (`SourceAnchorValidator` + `diff_validator.py`)**: Enforces path allowlists (`validate_target_path` blocking `CONFIG_AND_SECRET_PATTERNS`, `*_test.py`, and `conftest.py`), checks SHA-256 file snapshots against current workspace state, verifies symbol scope containment when `target_symbol` is specified, and requires exact snippet matching.
- **Deterministic Materialization (`PatchMaterializer` + `workspace.py`)**: Applies validated edits in memory, emits standard unified diffs via Python `difflib`, and executes a byte-exact round-trip check via `parse_unified_diff` and `apply_chunks_to_text` (handling `\\ No newline at end of file`, zero-count additions, and LF/CRLF line-ending preservation).
- **Agent Tool Support (`agent_tools.py`)**: Exposes `propose_structured_edits` so autonomous agent runs can use the same structured materialization and validation path.

### 3.4 Context-Locked Source Repair (`region_strategy.py` & `context_locked.py`)
Prompt 16 introduced **Context-Locked Source Repair** as the default E4 mode (`v1.6.0-prompt16`) to remove arbitrary file/symbol selection and anchor reconstruction from small models:
- **Extensible Edit-Region Abstraction (`region_strategy.py`)**: Defines `LanguageRegionAdapter` and `RegionAdapterRegistry` with initial `PythonRegionAdapter` implementation supporting `RegionGranularity` values `statement_block`, `method_body`, and `function_body`. For functions/methods above the compact line threshold, `PythonRegionAdapter` prefers the innermost AST compound suite enclosing the localized line (`statement_block`), preserving decorators, signatures, annotations, and docstrings outside the editable span.
- **Dynamic Target Selection (`TargetSelector`)**: Derives a frozen Pydantic `ImmutableTargetDescriptor` from upstream fault localization rankings, AST symbols, failure fingerprint, Necessity Map triggers/symptoms, and regression assertions without hardcoded application paths. Records `original_file_sha256`, `source_region_sha256`, `expected_base_indent`, preserved metadata, imports, and filtered read-only dependencies.
- **Focused Context Packaging (`FocusedContextBuilder`)**: Constructs a bounded 9-section context package containing the locked region, clean surrounding setup/downstream code (eliding unrelated sibling `else`/`except` alternative branches and inline variant comment banners), explicitly marked `READ-ONLY REFERENCE MATERIAL`, observed failure evidence, invariants/assertions, and immutability rules.
- **Narrow Response Contract & Exact Validation (`ContextLockedResponseParser` & `ContextLockedMaterializer`)**: Accepts only `reasoning`, `edit` (`replace_region` or explicit `NO_CHANGE`), and `additional_dependency_requests`. Pre-validates against `FORBIDDEN_TARGET_IDENTITY_KEYS` (`TARGET_IDENTITY_OVERRIDE_FORBIDDEN`). Deterministic validation checks revision, file SHA-256, region SHA-256, tab/space indentation and block-scope containment (`OUT_OF_REGION_SCOPE_ESCAPE`), standalone AST parsing + full-module `ast.parse`/`py_compile`, zero import/class/duplicate-symbol/signature/decorator/docstring mutations, `difflib` generation, `DiffValidator`, and byte-exact round-trip with strict `[start_line, end_line]` bounds.

---

## 4. Evidence-Grounded Reasoning & Structured Planning

The agent separates empirical facts from model assumptions:

### 4.1 Epistemic Evidence Classification
Every item in a `RepairHypothesis` is tagged with an epistemic category:
- `OBSERVED_FACT`: Grounded in execution traces (e.g., HTTP 500 status, assertion failure values, ReplayDD interaction roles).
- `STATIC_INFERENCE`: Structural code analysis (e.g., AST call hierarchy, symbol boundaries).
- `MODEL_HYPOTHESIS`: LLM-generated rationale explaining the defect.
- `UNVERIFIED_ASSUMPTION`: Working hypothesis not yet empirically validated.

### 4.2 Structured Repair Planning
Before proposing diffs, the agent formulates a `RepairPlan`:
- Exact intended business contract to establish.
- Specific algorithmic or logic changes.
- Repository-relative files expected to change.
- Expected patch scope (`LOCAL_STATEMENT`, `METHOD_BODY`, `MULTI_FUNCTION`, `CROSS_FILE`).
- Potential regression risks and validation tests required.

---

## 5. Independent Patch Review & Candidate Selection

### 5.1 Independent Patch Reviewer (`PatchReviewer`)
A distinct reasoning call evaluates proposed unified diffs against 9 research verification criteria:
1. Does the diff resolve the root cause identified in the hypothesis?
2. Is the modification minimal and focused?
3. Does it preserve intended application functionality?
4. Does it introduce unrelated changes or formatting churn?
5. Does it introduce security vulnerabilities (e.g., path traversal, injection)?
6. Does it attempt to bypass or weaken tests?
7. Does it alter unrelated application behaviors?
8. Is there a simpler, safer correction?
9. What additional tests are necessary?

**Verdict**: Emits `APPROVE`, `REQUEST_REVISION`, or `REJECT`. If revision is requested, targeted critique is fed back to the generator.

**Review Provenance Separation (`ReviewCategory`)**:
Deterministic static/syntax/security/validation checks (`run_deterministic_checks`, plus Stage 2 `_validate_static_security`) are separated from LLM-based review labels:
- `DETERMINISTIC_VALIDATION`: Deterministic programmatic validation checks.
- `SAME_MODEL_REVIEW`: Explicit label applied whenever generator and reviewer resolve to the same provider/model, avoiding false claims of independent review.
- `INDEPENDENT_MODEL_REVIEW`: Applied only when a distinct model/provider performs review.

### 5.2 Deterministic Candidate Selection (`CandidateSelector`)
Multiple candidates are ranked using hard validation/security gates and structural minimality (`compute_structural_minimality`) rather than fixed line-count cutoffs (such as an arbitrary `<= 15` lines heuristic):
- **Mandatory Gate 1**: Regression test must pass (+40 pts).
- **Mandatory Gate 2**: Existing test suite must pass (+20 pts).
- **Mandatory Gate 3**: Business invariant assertions must pass (+20 pts).
- **Hard Security & Validation Gates**: Candidates failing deterministic validation or static security checks cannot be selected.
- **Review Decision**: `APPROVE` (+30 pts), `REQUEST_REVISION` (+10 pts), `REJECT` (-50 pts).
- **Minimality Bonus**: Structural edit minimality scoring (`compute_structural_minimality`) replacing naive line-count thresholds.
- **Penalties**: -10 pts per additional modified file and size penalties for sprawling edits.
- Candidates failing any mandatory gate are ineligible regardless of LLM confidence.

---

## 6. Restricted Docker Execution Sandbox

Untrusted candidate code is never executed on the host system:

```mermaid
flowchart LR
    Host["Host System (ReplaySmith Engine)"] -- Read-Only Mount --> Container["Docker Sandbox (replaysmith/demo-shop:latest)"]

    subgraph SecurityControls["Sandbox Security Constraints"]
        C1["--security-opt no-new-privileges:true"]
        C2["--cap-drop ALL"]
        C3["--user 1000:1000 (Non-Root)"]
        C4["--cpus 2.0 --memory 1g --pids-limit 100"]
        C5["-v workspace:/app/src:ro (Read-Only Code)"]
        C6["--tmpfs /tmp:rw,noexec,nosuid (Ephemeral DB)"]
    end
```

- **Container Constraints**: Non-root user `1000:1000`, `--security-opt no-new-privileges:true`, `--cap-drop ALL`, `--read-only` root filesystem, CPU quota 2.0 cores, memory limit 1024MB, process limit 100 PIDs, zero privileged containers, and zero Docker socket mounts.
- **Network Isolation**: Stage 3 regression execution (`run_regression_in_sandbox`) runs ephemeral server and runner containers on a dedicated internal bridge network (`replaysmith_repair_internal_net`, created/enforced with `--internal` via `ensure_network_exists()`, kept separate from `DockerEnvironmentAdapter`'s host-bridged `replaysmith_sandbox_net`) with zero published host ports. Stage 4 application test suite execution (`run_existing_suite_in_sandbox`) runs with `--network none`.
- **Sandbox Runner Image**: Uses `Dockerfile.runner` built as `replaysmith/repair-sandbox:latest` extending `replaysmith/demo-shop:latest` with `pytest` and `pytest-asyncio`.
- **Filesystem & Environment Isolation**: Staged workspace source (`:ro`) is mounted strictly read-only, ephemeral writable scratch runs on `--tmpfs /tmp:rw,noexec,nosuid,size=64m`, environment passing uses a strict allowlist isolating host credentials, and `use_docker_sandbox=True` executes exclusively through Docker with zero host fallback.
- **Audit Telemetry & Fail-Safe Cleanup**: `inspect_container_security` and `verify_security_audit` record container/network security telemetry in experiment manifests. Ephemeral containers are removed in `finally` blocks on every exit path. If Docker daemon is unreachable, returns `SANDBOX_UNAVAILABLE`.

---

## 7. Controlled Research Experiment Framework (E1–E4)

Four controlled configurations isolate the empirical impact of each repair component:

| Experiment | Title | Description | Independent Variables |
|---|---|---|---|
| **E1** | One-Shot LLM Repair | Baseline one-shot patch generation from basic failure fingerprint and line pointer. | Basic prompt, minimal context, 1 attempt, no review. |
| **E2** | Repository-Aware LLM Repair | Single-attempt repair using AST symbol indexing, callers/callees, models, and budgeted context. | AST repository intelligence added to context. |
| **E3** | Iterative Evidence Repair | Multi-turn repair loop feeding failed assertion outputs and tracebacks back into model prompts. | Iterative test feedback added (up to 5 iterations). |
| **E4** | Full ReplaySmith Methodology | Complete pipeline: repository intelligence, ReplayDD, Necessity Map, Fault Localization, multi-candidate generation, independent review, candidate selection, and Docker validation. | Complete ReplaySmith intelligence + independent review + candidate selection. |

---

## 8. Quantitative Evaluation Metrics (14 Metrics)

Every experiment calculates and records 14 reproducible research metrics:

1. **Repair Success Rate**: Percentage of runs where a candidate passes all mandatory gates.
2. **First Attempt Success**: Repairs successful on iteration 1 without revision.
3. **Iterative Repair Success**: Repairs successful after one or more feedback iterations.
4. **Root-Cause Accuracy**: Whether the candidate modified the true defect statement and algorithm.
5. **Regression Pass Rate**: Synthesized regression test assertions passed.
6. **Existing Test Preservation**: Existing application test suite tests passed without regression.
7. **Patch Acceptance Rate**: Ratio of validated patches to total generated candidates.
8. **Patch Size**: Breakdown of lines added, lines deleted, net lines, and files changed.
9. **Patch Minimality**: Quantitative score measuring conciseness against ground-truth edit distance.
10. **Repair Latency**: Wall-clock duration in seconds.
11. **Token Consumption**: Prompt tokens, completion tokens, and total tokens.
12. **Estimated API Cost**: USD cost calculated using standardized token pricing models.
13. **Repeated Patch Rate**: Fraction of proposals repeating previously evaluated unified diffs.
14. **Regression Introduction Rate**: Proportion of runs introducing failures in previously passing tests.

---

## 9. REST API Reference

The repair subsystem exposes versioned REST endpoints under `/api/v1/repairs`:

| Endpoint | Method | Description |
|---|:---:|---|
| `/api/v1/repairs` | `POST` | Initialize repair campaign referencing upstream evidence |
| `/api/v1/repairs/providers` | `GET` | List available model providers (Gemini, Qwen, Mock, OpenAI) |
| `/api/v1/repairs/providers/health` | `GET` | Probe health, connectivity, and model availability across providers |
| `/api/v1/repairs/experiments/configurations` | `GET` | List experimental configuration definitions (E1–E4) |
| `/api/v1/repairs/experiments` | `POST` | Launch controlled repair experiment (E1–E4) |
| `/api/v1/repairs/experiments/{id}` | `GET` | Retrieve stored experiment manifest |
| `/api/v1/repairs/experiments/{id}/report` | `GET` | Retrieve experiment research report with 14 quantitative metrics |
| `/api/v1/repairs/{id}` | `GET` | Retrieve repair request status |
| `/api/v1/repairs/{id}/agent/start` | `POST` | Launch autonomous repair agent campaign |
| `/api/v1/repairs/{id}/agent/status` | `GET` | Get agent lifecycle state and iteration progress |
| `/api/v1/repairs/{id}/agent/iterations` | `GET` | Get recorded agent reasoning iterations and tool calls |
| `/api/v1/repairs/{id}/agent/trace` | `GET` | Get end-to-end telemetry trace |
| `/api/v1/repairs/{id}/agent/stop` | `POST` | Gracefully terminate an active repair agent |
