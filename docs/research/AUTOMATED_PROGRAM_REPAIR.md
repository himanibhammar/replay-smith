# Automated Program Repair (APR) Research & Empirical Evaluation

## 1. Research Motivation & Core Questions

Automated Program Repair (APR) for web services and e-commerce applications faces severe empirical challenges:
1. **The Plausible Patch Problem**: Candidate repairs frequently overfit to a single failing test by returning a hardcoded status code or deleting assertions without satisfying the underlying domain invariants.
2. **Oracle Entrenchment**: When test generators assert HTTP 500 status codes, APR tools "repair" defects by maintaining the crash.
3. **Localization Ambiguity in Straight-Line Code**: In straight-line basic blocks, Spectrum-Based Fault Localization (SBFL) assigns identical suspiciousness scores across all co-executed statements.

ReplaySmith investigates three primary research questions:

- **RQ1 (Evidence Utility)**: Does integrating ReplayDD minimization, Necessity Map interaction roles, and Ochiai tie-aware localization enable generation of valid repair candidates?
- **RQ2 (Invariant Discrimination)**: Does multi-stage validation against synthesized business invariants prevent plausible but invalid patches?
- **RQ3 (Regression Preservation)**: Can isolated candidate execution ensure that candidate repairs introduce zero regressions into existing application suites?

---

## 2. Benchmark Provenance & Generation Integrity

### 2.1 Target Defect Profile
- **Application**: DemoShop Reference E-Commerce Service (`demo-shop/src`).
- **Defect ID**: `BUG-001` (Fixed-amount coupon calculation defect in `checkout_service.py`).
- **Buggy Behavior**: Erroneously computes fixed discount $D = (\text{subtotal} \times \text{value}) / 100$, causing a flat ₹200.00 coupon to compute as ₹2400.00 on a ₹1200.00 order. This triggers an internal 500 error (`INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL`).
- **Target Source Revision**: `main` (`demo-shop-bug001`).

### 2.2 Patch Generation Provenance & Classification
In accordance with strict research integrity standards, the provenance of the repair candidate evaluated in the DemoShop BUG-001 benchmark is documented as follows:

- **Generator Provider Class**: `MockPatchGenerator` (`replaysmith.engine.repair.generator`).
- **Provider Identifier**: `mock`.
- **Model Metadata**: `{"mode": "deterministic_mock"}`.
- **External API Interaction**: **Zero live API requests**. No external LLM endpoint (OpenAI, Anthropic, Gemini, etc.) was queried.
- **Patch Origin**: The candidate patch was supplied as a registered benchmark fixture candidate within [`apps/backend/tests/test_repair_demoshop_benchmark.py`](file:///d:/data/vs%20code/replay-smith/apps/backend/tests/test_repair_demoshop_benchmark.py).
- **Classification**: **Mock-provider validated repair**.
- **Scientific Scope**: This benchmark establishes the end-to-end functionality of the 5-stage validation pipeline, isolated workspace patching, invariant verification, and regression prevention. **It does NOT claim autonomous LLM discovery of the fix**. Live, unconstrained LLM-generated APR remains an unverified capability to be evaluated in future research phases.

### 2.3 Hardcoded Logic Audit
The generic repair engine codebase was audited to ensure total architectural separation between application-specific benchmark fixtures and generic platform logic:

- **Core Engine Modules**:
  - [`replaysmith.engine.repair.models`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/models.py)
  - [`replaysmith.engine.repair.context_builder`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/context_builder.py)
  - [`replaysmith.engine.repair.diff_validator`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/diff_validator.py)
  - [`replaysmith.engine.repair.generator`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/generator.py)
  - [`replaysmith.engine.repair.workspace`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/workspace.py)
  - [`replaysmith.engine.repair.validator`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/validator.py)
  - [`replaysmith.engine.repair.service`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/service.py)
  - [`replaysmith.api.routes.repairs`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/api/routes/repairs.py)
- **Audit Result**: **Zero occurrences** of DemoShop, `checkout_service.py`, or BUG-001 specific logic, paths, or fixed implementations in the production engine.
- **Generic Fallback**: When no registered candidates are provided, `MockPatchGenerator` generates generic test placeholders targeting whichever file is present in the repair context.
- **Dynamic Invariant Extraction**: In `validator.py`, Stage 5 behavioral validation extracts invariant assertions dynamically from `context.test_assertions` rather than checking hardcoded business formulas.

---

## 3. Workspace Isolation vs. Execution Sandbox Guarantees

The repair execution architecture strictly delineates its isolation guarantees:

| Dimension | Implementation Mechanism | Guarantee Level |
|---|---|---|
| **Filesystem Copying** | `tempfile.TemporaryDirectory` with `shutil.copytree` (ignoring `.git`, caches) | Full filesystem copy; canonical repository isolated from modifications |
| **Path Traversal Protection** | `diff_validator.py` and `workspace.py` verify all target paths resolve within temp root | Rejects absolute paths, `../`, and traversal outside workspace |
| **Canonical Repository Immutability** | Canonical SHA-256 verified before and after campaign | Canonical code is never modified (`8c32eda938ae...`) |
| **Execution Medium** | Host Python subprocesses (`sys.executable -m uvicorn`, `pytest`) | Runs on host OS with dynamic high-port localhost binding |
| **Network Boundaries** | Localhost binding only on dynamically allocated OS port | No external network routing; restricted to local server communication |
| **Resource Constraints** | Subprocess timeouts (`timeout=120` regression, `timeout=60` existing suite) | Wall-clock execution bounds; **no OS cgroups, CPU pinning, or memory cages** |
| **Lifecycle Cleanup** | Automatic directory removal via Python context manager on exit or failure | Workspace is cleaned up regardless of pass/fail outcome |

> [!WARNING]
> ReplaySmith currently provides **Workspace Isolation** (isolated ephemeral directory trees with immutable canonical references), NOT **Sandbox Isolation** (containerized kernel namespaces, seccomp filters, or cgroup quotas). In unconstrained deployment environments, Docker-backed or WebAssembly sandboxes are recommended for untrusted candidate execution.

---

## 4. Synthesized Regression Test Oracle & Integrity

### 4.1 Regression Test Artifact
- **Test Artifact Path**: [`storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py`](file:///d:/data/vs%20code/replay-smith/storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py)
- **SHA-256 Hash**: `f0a0cd6c808aa839604edb394ca9096bfd90d6970dfd6d090a1c133984776f67` (100% verified match).
- **Artifact Protection**: `DiffValidator` enforces strict protection rules rejecting any candidate diff that touches `synthesized_test_path` or files matching `test_*.py`.
- **Planned vs Executed Assertions**: All **27 planned assertions** executed to completion without early termination.
- **Key Assertions Executed**:
  - `assert float(discount_amount) <= float(subtotal)`
  - `assert float(discount_amount) >= 0.0`
  - `assert float(discount_amount) == 200.0`
  - `assert float(subtotal) == 1200.0`
  - `assert float(tax_amount) == 50.0`
  - `assert float(total_amount) == 1050.0`
  - `assert resp_4.status_code == 201`

### 4.2 Differential Baseline Comparison
- **Buggy Baseline Execution**: Fails at HTTP status 500 (`INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL`), preventing valid order completion.
- **Candidate Repaired Execution**: Passes HTTP status 201 and all 27 financial ledger assertions.
- **Fixed Reference Execution**: Passes identically, confirming behavioral equivalence.

---

## 5. Candidate Repair Diff & Validation Outcomes

### 5.1 Accepted Repair Candidate Diff
```diff
--- a/src/demo_shop/services/checkout_service.py
+++ b/src/demo_shop/services/checkout_service.py
@@ -128,27 +128,3 @@
-            if settings.bug_mode and coupon.discount_type == "fixed_amount":
-                # BUGGY VARIANT:
-                # The developer erroneously treated the fixed discount numeric value as a percentage
-                # rate (e.g., 200% instead of a flat ₹200.00 reduction).
-                # This causes the discount to blow up, violating invoice ledger constraints and
-                # triggering an internal 500 error when finalizing the order.
-                discount_amount = (subtotal * coupon.discount_value) / Decimal("100.00")
-                if discount_amount > subtotal:
-                    logger.error(
-                        "BUG-001 TRIGGERED: Computed discount %s exceeds subtotal %s",
-                        discount_amount,
-                        subtotal,
-                    )
-                    raise HTTPException(
-                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
-                        detail={
-                            "error_code": "INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL",
-                            "message": (
-                                f"Internal invoice calculation failure: computed discount {discount_amount} "
-                                f"exceeds cart subtotal {subtotal}. Financial ledger integrity violated."
-                            ),
-                            "discount_amount": str(discount_amount),
-                            "subtotal": str(subtotal),
-                            "violated_invariant": "discount_amount <= subtotal",
-                        },
-                    )
-            else:
-                # FIXED / CLEAN VARIANT:
-                # Mathematically correct discount calculation bounded by subtotal.
-                discount_amount = self.coupon_service.calculate_discount(coupon, subtotal)
+            discount_amount = self.coupon_service.calculate_discount(coupon, subtotal)
```

### 5.2 5-Stage Empirical Validation Results

| Validation Stage | Check Description | Result | Details |
|---|---|:---:|---|
| **Stage 1: Patch Integrity** | Unified diff formatting, path security, isolated workspace apply | **PASS** | 1 file modified (+1 / -27 lines) |
| **Stage 2: Syntax Validation** | `py_compile` & AST compilation | **PASS** | 0 syntax or AST parse errors |
| **Stage 3: Regression Test** | Exact synthesized regression test execution | **PASS** | Test hash verified, all 27 assertions passed |
| **Stage 4: Existing Test Suite** | Full DemoShop test suite execution | **PASS** | **42 / 42 tests passed (0 regressions)** |
| **Stage 5: Behavioral Validation** | Contrast comparison with baseline buggy and fixed reference | **PASS** | Invariants validated; financial ledger balanced |

---

## 6. Quantitative Research Metrics

| Metric | Target Definition | Observed Benchmark Result |
|---|---|:---:|
| **Patch Generation Success Rate** | Syntactically valid candidate patches generated | **100.0%** (1/1) |
| **Patch Application Rate** | Candidates applying cleanly in isolated workspace | **100.0%** (1/1) |
| **Regression Repair Rate** | Candidates passing synthesized regression test | **100.0%** (1/1) |
| **Existing Test Pass Rate** | Candidates preserving existing test suite passing rate | **100.0%** (42/42) |
| **Validated Repair Rate** | Candidates passing all 5 mandatory validation stages | **100.0%** (1/1) |
| **Candidate Count** | Total candidates generated per repair campaign | **1** |
| **Patch Size** | Total lines modified (added + removed) | **28 lines** (+1 / -27) |
| **Regression Test Hash Stability** | Whether exact test artifact SHA-256 hash was preserved | **VERIFIED STABLE (`f0a0cd6c...`)** |
| **Canonical Repo Invariant** | Canonical repository files modified during campaign | **0 files (100% clean)** |

---

## 7. Research Terminology & Taxonomy

To ensure scientific precision across all ReplaySmith publications, benchmark reports, and documentation, the following definitions are strictly applied:

1. **Mock-Provider Validated Repair**:
   A repair candidate supplied via a deterministic test fixture or mock generator that cleanly passes the multi-stage validation pipeline, establishing the correctness of the validation and invariant-checking machinery without claiming autonomous discovery.
2. **LLM-Generated Validated Repair**:
   A repair candidate synthesized autonomously by a live large language model via API without human intervention or pre-specified templates, which subsequently passes all validation stages.
3. **Regression-Validated Candidate**:
   A candidate patch that compiles and successfully passes all synthesized regression assertions and business invariants for the target failure scenario.
4. **Existing-Test-Validated Candidate**:
   A candidate patch that passes all regression assertions AND causes zero regressions across the pre-existing application test suite (e.g., 42/42 passing in DemoShop).
5. **Research-Confirmed Repair**:
   A repair that is verified across multiple independent benchmarks, confirmed to satisfy domain financial ledger invariants, proven to preserve existing suite guarantees, and audited for lack of test tampering or plausible patch shortcuts.

---

## 8. Threats to Validity & Known Limitations

1. **Single-Benchmark Scope**: While the repair pipeline is completely application-independent and generic, empirical evaluation to date has been conducted against DemoShop BUG-001. Additional multi-service benchmarks will be evaluated in future iterations.
2. **Equivalence Class Ties**: In straight-line code paths, the Ochiai spectrum cannot distinguish between the 15 co-executed statements in `checkout_service.py`. The repair context builder mitigates this by providing the full tie group and attaching explicit caution notices in the repair report.
3. **Workspace vs. Sandbox Boundary**: Candidate tests currently run in isolated filesystem workspaces with host Python subprocesses. Subprocess timeouts prevent infinite loops, but strict CPU/memory limits require containerized execution.
4. **Mock vs. Live Generation**: The current benchmark proves validation gate efficacy using a mock provider; autonomous generation by frontier LLMs requires future empirical validation with live API endpoints.
