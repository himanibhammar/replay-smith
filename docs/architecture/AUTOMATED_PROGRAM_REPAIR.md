# Automated Program Repair (APR) Architecture

## 1. System Overview

The **Automated Program Repair (APR) Engine** in ReplaySmith automates the generation, isolated application, and multi-stage empirical validation of source-code repairs for production defects.

Traditional APR tools often operate on sparse test failures, guessing patches based on failing assertions without knowing which interactions caused the failure, which were setup dependencies, or which code lines are genuinely suspicious. In contrast, ReplaySmith constructs an **Evidence-Backed Repair Context** synthesizing the complete causal history established by preceding subsystems:

1. **ReplayDD**: $1$-minimal workflow isolating the failure to essential interactions.
2. **Necessity Map**: Categorized interaction roles (`TRIGGER`, `SETUP`, `NOISE`, `SYMPTOM`, `UNCLEAR`).
3. **Regression Test Synthesis**: Standalone, executable `pytest` test artifact with business invariants and verified cryptographic hash.
4. **Fault Localization**: Spectrum-based Ochiai suspiciousness ranking, tie-group equivalence classes, and dual-dimension audit grades (Spectrum Adequacy & Localization Discrimination).

```mermaid
flowchart TD
    subgraph UpstreamEvidence["Upstream ReplaySmith Evidence"]
        E1["ReplayDD Minimized Workflow"]
        E2["Necessity Map Interaction Roles"]
        E3["Synthesized Regression Test (SHA-256)"]
        E4["Fault Localization (Ochiai + Tie Groups)"]
    end

    subgraph ContextCompilation["Repair Context Compilation"]
        C1["Secret Redaction Engine"]
        C2["Source Code Window Extractor"]
        C3["Tie-Aware Caution Formulator"]
        E1 & E2 & E3 & E4 --> C1 & C2 & C3
        C1 & C2 & C3 --> RC["RepairContext"]
    end

    subgraph Generation["Provider-Independent Patch Generation"]
        RC --> PG["PatchGenerator Interface"]
        PG -->|Mock / Deterministic| MOCK["MockPatchGenerator"]
        PG -->|OpenAI / Anthropic / Gemini| LLM["LLMPatchGenerator"]
        PG -->|Unconfigured| UNC["UnconfiguredPatchGenerator"]
        MOCK & LLM --> DV["DiffValidator (Anti-Tamper & Security)"]
        DV --> PC["PatchCandidate (Unified Diff)"]
    end

    subgraph Validation["5-Stage Isolated Validation Pipeline"]
        PC --> S1["Stage 1: Patch Integrity & Isolated Workspace Apply"]
        S1 --> S2["Stage 2: Python Syntax & AST Compilation"]
        S2 --> S3["Stage 3: Exact Synthesized Regression Test"]
        S3 --> S4["Stage 4: Target Application Existing Test Suite"]
        S4 --> S5["Stage 5: Contrast Comparison & Business Invariants"]
    end

    subgraph Reporting["Repair Reporting & Metrics"]
        S5 --> RR["RepairReport (Outcome, Research Metrics, Limitations)"]
    end
```

---

## 2. Evidence-Backed Context Compilation

The `RepairContextBuilder` compiles an empirical evidence bundle that prevents hallucinated or out-of-scope patch proposals:

### 2.1 Workflow & Interaction Roles
- **Trigger Interactions**: Primary interaction causing defect activation (e.g., checkout submission with coupon).
- **Setup Interactions**: State prerequisites (e.g., authentication, cart addition).
- **Symptom Interactions**: Downstream observations that reflect defect manifestation, explicitly distinguished from root causes.
- **Unclear Classifications**: Kept uncertain without false promotions to confirmed causal dependencies.

### 2.2 Invariant-Driven Regression Specification
- The exact synthesized regression test artifact (`.py`) is verified using SHA-256 before validation.
- Assertions enforcing business invariants (e.g. `discount <= subtotal`, `tax_amount == 50.0`, `total == 1050.0`) are captured in prompt context.

### 2.3 Tie-Aware Localization Guardrails
- Where straight-line execution blocks produce equal Ochiai scores across multiple statements (e.g., 15 statements in DemoShop BUG-001), the context engine does NOT present a random or line-number-based tie break.
- It attaches an explicit caution notice:
  > *"IMPORTANT: The highest Ochiai score is shared by an equivalence class of 15 statements. The localization spectrum cannot distinguish which statement is the true defect. Inspect the complete block of code, not just line 1 of the tie group."*

### 2.4 Credential and Secret Redaction
- All request bodies, headers, and dynamic rebinding templates are sanitized through recursive key and bearer-token regex masks before transmission to model providers.

---

## 3. Provider-Independent Patch Generation

Patch generation is decoupled from specific model providers via the `PatchGenerator` abstract base class:

| Provider Adapter | Use Case | Configuration Mechanism |
|---|---|---|
| `MockPatchGenerator` | Unit testing, offline CI/CD, and deterministic benchmark reproduction | In-memory candidate registry or default synthetic generator |
| `LLMPatchGenerator` | Live LLM-assisted repair | `REPAIR_PROVIDER`, `REPAIR_LLM_API_KEY`, `OPENAI_API_KEY` |
| `UnconfiguredPatchGenerator` | Missing credentials / offline mode | Emits explicit `REPAIR_PROVIDER_NOT_CONFIGURED` without fabricating responses |

### 3.1 Strict Unified Diff Validation
Every generated candidate diff must satisfy:
1. Valid unified diff format (`--- a/...`, `+++ b/...`, `@@ -l,s +l,s @@`).
2. Relative paths strictly within target repository root.
3. Path traversal defense (rejecting `..`, `/`, and drive letters).
4. Anti-tamper rules prohibiting modification of:
   - Synthesized regression test files (`test_regression_*.py`).
   - Application test suites (`tests/`, `test_*.py`).
   - Repository metadata (`.git/`).
   - ReplaySmith storage artifacts (`storage/`).
   - Environment configurations (`.env`).

---

## 4. Isolated Workspace Architecture

A core safety invariant of ReplaySmith is: **Generated patches never touch the canonical repository working tree.**

The `IsolatedWorkspace` manages ephemeral directory copies in system temporary storage:
- Staged with clean-slate application source files.
- Candidate patch applied using context-matching hunk application.
- Subprocess executions point `PYTHONPATH` to the isolated workspace in front of the base repository.
- Automatic cleanup occurs in `finally` blocks upon completion or failure.

---

## 5. Multi-Stage Empirical Validation Pipeline

Every proposed candidate patch traverses a 5-stage validation gate:

```mermaid
sequenceDiagram
    participant Orchestrator as RepairService
    participant WS as IsolatedWorkspace
    participant Validator as PatchValidator
    participant Target as Isolated DemoShop Server
    participant Pytest as Pytest Subprocess

    Orchestrator->>WS: setup() ephemeral workspace
    Orchestrator->>WS: apply_patch(candidate)
    WS-->>Validator: Stage 1: Integrity OK (+1/-27 lines)

    Validator->>Validator: Stage 2: py_compile & ast.parse
    Note over Validator: Syntax verification passed

    Validator->>Target: Launch ephemeral uvicorn on isolated port
    Target-->>Validator: /health ready (HTTP 200)

    Validator->>Pytest: Run synthesized regression test (BUG_MODE=True)
    Pytest-->>Validator: Stage 3: All 27 assertions PASSED

    Validator->>Pytest: Run existing test suite (42 tests)
    Pytest-->>Validator: Stage 4: 42/42 tests PASSED (0 regressions)

    Validator->>Validator: Stage 5: Invariant contrast verification
    Validator-->>Orchestrator: PatchValidationResult(VALIDATED)
    Orchestrator->>WS: cleanup()
```

### Candidate Validation Status Lifecycle

```
[GENERATED]
     |
     +--> [REJECTED] (malformed diff / path traversal / test tampering)
     |
     +--> [APPLY_FAILED] (patch hunk does not match target file)
     |
     +--> [STATIC_VALIDATION_FAILED] (Python syntax / AST error)
     |
     +--> [REGRESSION_FAILED] (synthesized regression assertions fail)
     |
     +--> [EXISTING_TESTS_FAILED] (target application suite regresses)
     |
     v
[VALIDATED] (all 5 stages verified)
```

---

## 6. REST API Endpoints

The repair subsystem exposes versioned endpoints under `/api/v1/repairs`:

| Endpoint | Method | Summary |
|---|:---:|---|
| `/api/v1/repairs` | `POST` | Create repair campaign referencing upstream evidence |
| `/api/v1/repairs/{repair_id}` | `GET` | Retrieve repair campaign status |
| `/api/v1/repairs/{repair_id}/generate` | `POST` | Generate candidate repair patches |
| `/api/v1/repairs/{repair_id}/candidates` | `GET` | List candidate patches |
| `/api/v1/repairs/candidates/{candidate_id}` | `GET` | Get candidate patch diff and metadata |
| `/api/v1/repairs/candidates/{candidate_id}/validate` | `POST` | Execute 5-stage validation in isolated workspace |
| `/api/v1/repairs/candidates/{candidate_id}/validation` | `GET` | Retrieve detailed validation logs and results |
| `/api/v1/repairs/{repair_id}/report` | `GET` | Compile final repair report and research metrics |

---

## 7. Security Controls

1. **Untrusted Input Treatment**: All generated model diffs are treated as untrusted text.
2. **Sandbox Isolation**: Modifications occur exclusively in isolated temporary directories.
3. **Prohibited Path Enforcement**: Diffs attempting to modify test or benchmark directories are rejected immediately.
4. **Credential Redaction**: Sensitive authorization headers and passwords are stripped from prompt context.
5. **No Automatic Commits or Pushes**: The engine produces validation reports; it never pushes or merges code automatically.

