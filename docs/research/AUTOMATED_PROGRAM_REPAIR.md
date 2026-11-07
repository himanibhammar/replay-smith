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

## 2. DemoShop BUG-001 Empirical Benchmark

### 2.1 Target Defect Profile
- **Application**: DemoShop Reference E-Commerce Service (`demo-shop/src`).
- **Defect ID**: `BUG-001` (Fixed-amount coupon calculation defect in `checkout_service.py`).
- **Buggy Behavior**: Erroneously computes fixed discount $D = (\text{subtotal} \times \text{value}) / 100$, causing a flat ₹200.00 coupon to compute as ₹2400.00 on a ₹1200.00 order. This triggers an internal 500 error (`INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL`).
- **Target Source Revision**: `main` (`demo-shop-bug001`).

### 2.2 Synthesized Regression Test Oracle
- **Test Artifact Path**: [`storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py`](file:///d:/data/vs%20code/replay-smith/storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py)
- **SHA-256 Hash**: `f0a0cd6c808aa839604edb394ca9096bfd90d6970dfd6d090a1c133984776f67`
- **Key Assertions Executed**:
  - `assert float(discount_amount) <= float(subtotal)`
  - `assert float(discount_amount) >= 0.0`
  - `assert float(discount_amount) == 200.0`
  - `assert float(subtotal) == 1200.0`
  - `assert float(tax_amount) == 50.0`
  - `assert float(total_amount) == 1050.0`
  - `assert resp_4.status_code == 201`

---

## 3. Candidate Repair Diff & Validation Outcomes

### 3.1 Accepted Repair Candidate Diff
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

### 3.2 5-Stage Empirical Validation Results

| Validation Stage | Check Description | Result | Details |
|---|---|:---:|---|
| **Stage 1: Patch Integrity** | Unified diff formatting, path security, isolated workspace apply | **PASS** | 1 file modified (+1 / -27 lines) |
| **Stage 2: Syntax Validation** | `py_compile` & AST compilation | **PASS** | 0 syntax or AST parse errors |
| **Stage 3: Regression Test** | Exact synthesized regression test execution | **PASS** | Test hash verified, all 27 assertions passed |
| **Stage 4: Existing Test Suite** | Full DemoShop test suite execution | **PASS** | **42 / 42 tests passed (0 regressions)** |
| **Stage 5: Behavioral Validation** | Contrast comparison with baseline buggy and fixed reference | **PASS** | Invariants validated; financial ledger balanced |

---

## 4. Quantitative Research Metrics

| Metric | Target Definition | Observed Benchmark Result |
|---|---|:---:|
| **Patch Generation Success Rate** | Syntactically valid candidate patches generated | **100.0%** (1/1) |
| **Patch Application Rate** | Candidates applying cleanly in isolated workspace | **100.0%** (1/1) |
| **Regression Repair Rate** | Candidates passing synthesized regression test | **100.0%** (1/1) |
| **Existing Test Pass Rate** | Candidates preserving existing test suite passing rate | **100.0%** (42/42) |
| **Validated Repair Rate** | Candidates passing all 5 mandatory validation stages | **100.0%** (1/1) |
| **Candidate Count** | Total candidates generated per repair campaign | **1** |
| **Patch Size** | Total lines modified (added + removed) | **28 lines** (+1 / -27) |
| **Regression Test Hash Stability** | Whether exact test artifact SHA-256 hash was preserved | **VERIFIED STABLE** |
| **Canonical Repo Invariant** | Canonical repository files modified during campaign | **0 files (100% clean)** |

---

## 5. Threats to Validity & Known Limitations

1. **Single-Benchmark Scope**: While the repair pipeline is completely application-independent and generic, empirical evaluation to date has been verified against DemoShop BUG-001. Additional multi-service benchmarks will be introduced in future iterations.
2. **Equivalence Class Ties**: In straight-line code paths, the Ochiai spectrum cannot distinguish between the 15 co-executed statements in `checkout_service.py`. The repair context builder mitigates this by providing the full tie group and attaching explicit caution notices.
3. **Execution Isolation Trade-offs**: In the current benchmark, candidate tests execute in isolated ephemeral workspaces with subprocess uvicorn servers. In environments where Docker is available, Docker container mounting offers additional container-level isolation.

