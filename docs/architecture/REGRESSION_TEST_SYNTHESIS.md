# Automated Regression Test Synthesis and Verification Engine

## 1. System Overview

The **Automated Regression Test Synthesis and Verification Engine** is the culminating subsystem in ReplaySmith. It transforms minimized, causal failure traces produced by **ReplayDD** ($1$-minimal subset) and **Necessity Map** (interaction role classifications) into standalone, idiomatic Python `pytest` regression suites.

Unlike standard capture-and-replay tools that simply re-issue HTTP interactions and assert that the server crashes with HTTP 500, ReplaySmith addresses the foundational **Oracle Problem in Automated Debugging**:
- An observed HTTP 500 status code represents a **defect symptom**, not intended system behavior.
- A test that asserts HTTP 500 merely *entrenches the defect*: it passes on broken code and fails when engineers fix the bug.
- A true regression test must specify the **expected correct business invariants**, ensuring that the test fails on buggy variants and passes cleanly once fixed.

---

## 2. The Oracle Problem & Theoretical Framing

### 2.1 Defect Reproduction vs. Regression Specification

```
                                 Recorded Trace (HAR)
                                          |
                                          v
+-----------------------------------------------------------------------------------+
| Naive Record-and-Replay Approach (The Anti-Pattern):                             |
|   Step 4: POST /checkout                                                          |
|   assert response.status_code == 500  <-- Codifies the failure!                   |
|                                                                                   |
|   Buggy Application (BUG_MODE=True):   PASS (500 == 500)   [INCORRECT CONFIDENCE] |
|   Fixed Application (BUG_MODE=False):  FAIL (201 != 500)   [FALSE ALARM / BROKEN] |
+-----------------------------------------------------------------------------------+

                                          vs

+-----------------------------------------------------------------------------------+
| ReplaySmith Invariant-Driven Synthesis:                                           |
|   Step 4: POST /checkout                                                          |
|   assert response.status_code == 201                                              |
|   assert float(data.get('discount_amount', 0)) <= float(data.get('subtotal', 0))  |
|   assert float(data.get('total_amount', 0)) == round(...)                         |
|                                                                                   |
|   Buggy Application (BUG_MODE=True):   FAIL (500 != 201, invariant violated)      |
|   Fixed Application (BUG_MODE=False):  PASS (201 == 201, ledger balanced)         |
+-----------------------------------------------------------------------------------+
```

### 2.2 Formal Acceptance Criterion: Discriminating Verification

A synthesized test $T$ is scientifically valid if and only if:

$$\text{Result}(T, \mathcal{A}_{\text{buggy}}) = \text{FAIL} \quad \land \quad \text{Result}(T, \mathcal{A}_{\text{fixed}}) = \text{PASS}$$

Where:
- $\mathcal{A}_{\text{buggy}}$ is the target application executing the defective branch under identical configuration.
- $\mathcal{A}_{\text{fixed}}$ is the corrected application variant.
- Both evaluations are executed against a clean, pre-seeded state reset.

---

## 3. End-to-End Synthesis Architecture

```mermaid
flowchart TD
    A["1-Minimal Workflow (ReplayDD)"] --> C["Synthesis Coordinator (SynthesisService)"]
    B["Necessity Roles (Necessity Map)"] --> C
    
    C --> D["Contract Extractor (ContractExtractor)"]
    D --> E["Oracle Selector (OracleSelector)"]
    E --> F["Assertion Planner (AssertionPlanner)"]
    
    F --> G["Code Generator (PytestGenerator)"]
    G --> H["Fixture Generator (Database Reset / Client)"]
    G --> I["HTTP Step Generator (Rebinding & Assertions)"]
    
    G --> J["Standalone test_regression_*.py"]
    
    J --> K["Buggy/Fixed Verifier (BuggyFixedVerifier)"]
    K --> L["Subprocess Test Runner (TestRunner)"]
    L --> M["N Buggy Executions (TARGET_BASE_URL_BUGGY)"]
    L --> N["N Fixed Executions (TARGET_BASE_URL_FIXED)"]
    
    M --> O["Quality Validator (QualityValidator)"]
    N --> O
    O --> P["SynthesisReport Artifact & Storage"]
```

---

## 4. Subsystem Components

### 4.1 Behavior Contract Extraction (`ContractExtractor`)
The `ContractExtractor` inspects the retained interaction sequence and infers expected behavior contracts generically without application hardcoding:
1. **Generic HTTP/REST Semantic Inference**: Infers expected status codes from baseline workflow evidence. For interactions that succeeded in baseline (< 400), it preserves the observed status code (`200`, `201`, `204`). For failing interactions (status $\ge 400$ representing the defect symptom), the expected status is marked unknown (`None`) and is **never fabricated** as 200 or 201 without trustworthy explicit contract evidence.
2. **Generic Schema Key Extraction**: For successful baseline responses ($< 400$), extracts JSON payload schema keys as required fields. Error responses are strictly excluded to prevent injecting defect payloads (e.g. `{"detail": ...}`) into success contracts.
3. **Decoupled Domain Contract Overlay**: Business invariants and domain ledger checks (such as `discount_amount <= subtotal`, `discount_amount == 200.0`, `total_amount == (subtotal - discount_amount) + tax_amount`) are injected via external domain contract fixtures (e.g. `DEMOSHOP_BUG001_CONTRACTS` or `explicit_user_assertions`), completely isolating the generic engine from application domain logic.
4. **Clean Variant Differential**: When clean execution traces exist, diffs observed success schemas against failure traces.

### 4.2 Oracle Selection Hierarchy (`OracleSelector`)
Prioritizes assertion generation so that domain and financial invariants serve as the **Primary Regression Oracle**:
1. **Level 1: Explicit User Assertions**: User-defined business invariants supplied via configuration or API overrides.
2. **Level 2: Inferred Business & Financial Invariants**: Domain invariants (e.g. `discount_amount <= subtotal`, `total_amount == ...`, `len(items) > 0`) evaluated directly on response evidence (`data` envelope or structured `detail` error). Evaluated **first** so regressions report domain violations as primary diagnostics.
3. **Level 3: Response Schema Contracts**: Structural entity checks confirming required payload fields are populated.
4. **Level 4: API & Status Contracts**: Canonical REST status codes (`< 400`), strictly omitted if the expected status is unknown (`None`). Never asserts HTTP 500.

### 4.3 Secure Credential Management
Generated regression tests avoid embedding raw production or development password strings:
- The generated preamble defines `_require_credential(var_name, fallback_var=None)`.
- If credentials are unset, the test fails immediately with a clear `RuntimeError` configuration error rather than attempting replay with hardcoded fallbacks.
- `QualityValidator` strictly scans generated test artifacts, rejecting any artifact containing embedded password defaults (`AlicePassword123!` or `AdminPassword123!`).
4. **Level 4: Inferred Domain Invariants**: Numerical and relational constraints evaluated with float casting to eliminate lexicographical string comparison traps.

### 4.3 Test Code Generation (`PytestGenerator`)
Produces standalone, self-contained Python files:
- **Zero Framework Lock-In**: Requires only standard `pytest` and `httpx`. No ReplaySmith modules are required at test runtime.
- **Dynamic Variable Propagation**: Context dictionaries capture dynamic values (e.g. JWT tokens, entity IDs) and rebind them to downstream `Authorization` headers and request parameters.
- **Traceability Without Secret Leakage**: Preserves original interaction IDs and Necessity Map roles as header comments above each step, while production passwords and secrets resolve dynamically via `os.environ.get(...)` with local test fallbacks.
- **Deterministic State Isolation**: Auto-use fixtures authenticate as admin and trigger clean-slate database resets before test execution.

---

## 5. Dual Buggy/Fixed Verification Engine

### 5.1 Verification Outcome Matrix

| Outcome | Buggy Result | Fixed Result | Interpretation | Quality Impact |
| :--- | :--- | :--- | :--- | :--- |
| `SUCCESS` | **FAIL** | **PASS** | Cleanly discriminates defect from fix. Valid regression test. | Rated `HIGH` |
| `FALSE_PASS` | **PASS** | **PASS** | Test does not detect defect on buggy variant (weak assertion). | `REJECTED` |
| `FALSE_FAILURE`| **FAIL** | **FAIL** | Test fails even on fixed variant (incorrect assertion / broken setup). | `REJECTED` |
| `FLAKY` | Variable | Variable | Non-deterministic test outcome across identical repeat runs. | Rated `MEDIUM` / `LOW` |
| `ENVIRONMENT_ERROR`| Exception | Exception | Network timeout, port conflict, or target crash during execution. | Rated `LOW` |

### 5.2 Determinism & Flakiness Metric ($H_{1,5}$)

To satisfy scientific repeatability requirements ($H_{1,5}$), the verifier executes $N$ repetitions (default $N=5$) on both application variants with fresh database resets between iterations.

The flakiness score $F \in [0.0, 1.0]$ is defined as:

$$F = \frac{\text{Var}(\text{Buggy Runs}) + \text{Var}(\text{Fixed Runs})}{2}$$

Where:
$$\text{Var}(R) = 1.0 - \max\left(\frac{\text{Passed}(R)}{|R|}, \frac{\text{Failed}(R)}{|R|}\right)$$

A completely deterministic test that cleanly fails 5/5 buggy runs and passes 5/5 fixed runs achieves $F = 0.0$.

---

## 6. Quality Validation & Safety Guardrails

The `QualityValidator` evaluates synthesized test cases and enforces strict rejection rules:
1. **Anti-500 Guardrail**: Any test asserting `status_code == 500` is immediately rejected.
2. **Invariant Requirement**: Tests must include business or relational invariants; tests asserting only HTTP status codes are downgraded to `LOW`.
3. **Secret Leakage Prevention**: Source code is scanned for unredacted JWT tokens (`bearer eyj...`), live API keys (`sk-live-...`), and hardcoded plaintext credentials outside `os.environ`.
4. **Discrimination Check**: Rejects any test that fails on the fixed build or passes on the buggy build.

---

## 7. Storage and API Schema

### 7.1 Synthesis Report Artifact (`SynthesisReport`)
Stored at `<storage_dir>/<workflow_id>/syntheses/<synthesis_id>.json`:
- `synthesis_id`: Unique synthesis identifier (`synth-*`).
- `workflow_id`: Source workflow UUID.
- `target_failure_hash`: Structural failure fingerprint $H^*$.
- `test_case`: Structured `SynthesizedTestCase` model.
- `generated_code`: Raw Python pytest source code string.
- `generated_file_path`: Path to saved executable `.py` test file.
- `verification`: Complete `BuggyFixedVerificationResult` record.
- `quality_metrics`: Calculated `SynthesisQualityMetrics`.
- `summary_narrative`: Human-readable synthesis executive summary.

### 7.2 API Endpoints
- `POST /api/v1/workflows/{workflow_id}/synthesize`: Triggers regression test synthesis and optional verification.
- `GET /api/v1/workflows/{workflow_id}/syntheses`: Lists all prior synthesis runs for a workflow.
- `GET /api/v1/synthesis/{synthesis_id}`: Retrieves full canonical synthesis report artifact.
- `GET /api/v1/synthesis/{synthesis_id}/report`: Retrieves formatted summary descriptor.
- `GET /api/v1/synthesis/{synthesis_id}/code`: Downloads or streams generated `.py` test code.

---

## 8. Test Suite Structure & Reconciled Accounting

To prevent double-counting across repository test suites, tests are organized and accounted as follows:

| Test Subsystem | File Location | Test Count | Scope |
| :--- | :--- | :---: | :--- |
| **Synthesis Models** | `apps/backend/tests/test_synthesis_models.py` | 5 | Pydantic model validation & schema constraints |
| **Synthesis Analysis** | `apps/backend/tests/test_synthesis_analysis.py` | 3 | Generic contract extraction, oracle ranking, planning |
| **Synthesis Generators** | `apps/backend/tests/test_synthesis_generators.py` | 3 | Fixture, step, and pytest file code generation |
| **Synthesis Verification** | `apps/backend/tests/test_synthesis_verification.py` | 3 | Subprocess runner, verifier, quality validator |
| **Synthesis API** | `apps/backend/tests/test_synthesis_api.py` | 3 | FastAPI lifecycle, persistence reload, 404 handling |
| **Synthesis Benchmark** | `apps/backend/tests/test_synthesis_demoshop_benchmark.py` | 1 | End-to-end DemoShop BUG-001 empirical verification |
| **Synthesis Subsystem Total** | | **18** | Complete synthesis coverage |
| **Core Backend Tests** | Ingestion, Rebinding, Replay, ReplayDD, Necessity | 160 | Core engine subsystems |
| **Total Backend Test Suite** | `pytest apps/backend/tests` | **178** | All backend tests (160 core + 18 synthesis) |
| **DemoShop Reference Suite** | `pytest demo-shop/tests` | **38** | Reference app standalone test suite |
| **Total Distinct Repository Suite** | | **216** | Reconciled non-overlapping test suite |
