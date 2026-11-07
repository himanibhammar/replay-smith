# DemoShop BUG-001 Fault Localization Empirical Benchmark Evaluation

## 1. Benchmark Objective

This document reports the empirical research evaluation of ReplaySmith's **Fault Localization Engine** on the reference e-commerce benchmark **DemoShop BUG-001**.

The evaluation investigates whether an automated, application-independent Spectrum-Based Fault Localization (SBFL) engine using the **Ochiai suspiciousness coefficient** can accurately isolate the root-cause defect statement responsible for a reproduced HTTP failure without human assistance or domain-specific heuristics.

---

## 2. Ground Truth Defect Specification: DemoShop BUG-001

- **Target File**: `demo_shop/services/checkout_service.py`
- **Defect Lines**: `128 - 154`
- **Root Defect Statement**: Line 134:
  ```python
  discount_amount = (subtotal * coupon.discount_value) / Decimal("100.00")
  ```
- **Defect Mechanism**:
  For flat discount coupons (`discount_type == "fixed_amount"` such as `FLAT200`), the numeric value `200.00` is erroneously multiplied as a percentage rate rather than deducted as a flat currency amount. For a ₹1200 subtotal, this yields a ₹2400 discount, which exceeds the cart subtotal, triggering an internal 500 error:
  `INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL: Financial ledger integrity violated.`
- **Target Structural Failure Fingerprint $H^*$**:
  `d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3`

---

## 3. Benchmark Execution Spectra

To establish contrast between failure-inducing and correct behavior, ReplaySmith evaluated **7 test execution runs** against the **identical application revision** inside an isolated Docker container (`replaysmith/demo-shop:latest` with `BUG_MODE=true` on port 8041):

### 3.1 Distinct Failing Test Executions ($N_f = 2$)
1. **`exec_demoshop_bug001_fail_cart_a`**: Minimal regression workflow reproducing the failure on Cart A:
   - User: `alice@example.com`
   - Cart: Product 1 (Keyboard ₹1000) + Product 4 (Desk mat ₹200) $\rightarrow$ Subtotal ₹1200
   - Coupon: `FLAT200`
   - Outcome: **HTTP 500** (`INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL`, discount ₹2400 > ₹1200)
2. **`exec_demoshop_bug001_fail_cart_b`**: Independent operational scenario reproducing the failure on Cart B:
   - User: `bob@example.com`
   - Cart: Product 2 (USB-C Cable ₹250) + Product 3 (Wireless Mouse ₹500) $\rightarrow$ Subtotal ₹750
   - Coupon: `FLAT200`
   - Outcome: **HTTP 500** (`INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL`, discount ₹1500 > ₹750)

### 3.2 Diverse Passing Test Executions ($N_p = 5$)
All passing executions were executed against the same buggy container with clean database resets:
1. **`exec_pass_auth`**: User login authentication (`POST /api/v1/auth/login` $\rightarrow$ 200 OK).
2. **`exec_pass_catalog`**: Product catalog browsing (`GET /api/v1/products`, `GET /api/v1/products/1` $\rightarrow$ 200 OK).
3. **`exec_pass_cart`**: Shopping cart management (`POST /api/v1/cart/items`, `GET /api/v1/cart` $\rightarrow$ 200 OK).
4. **`exec_pass_checkout_nocoupon`**: Standard checkout without coupon (`POST /api/v1/checkout` $\rightarrow$ **201 Created**).
   *Critical contrast*: Exercises standard order finalization and invoice calculations in `checkout_service.py` without touching coupon branches.
5. **`exec_pass_checkout_percent_coupon`**: Checkout with percentage coupon `WELCOME10` (`POST /api/v1/checkout` $\rightarrow$ **201 Created**).
   *Critical contrast*: Exercises coupon discount calculations (`coupon_service.calculate_discount`) without triggering the `fixed_amount` arithmetic defect branch.

---

## 4. Empirical Research Findings: Two Independent Evidence Dimensions

The Fault Localization Engine evaluated all execution traces and independently graded two orthogonal scientific dimensions:

### 4.1 Dimension A: Spectrum Adequacy
- **Adequacy Grade**: **HIGH** (also recorded in schema as `evidence_quality: HIGH` for backward compatibility)
- **Test Diversity Score**: `1.00`
- **Execution Spectra**: 7 executions (2 distinct failing scenarios, 5 distinct passing scenarios)
- **Revision Consistency**: Strict single revision (`demo-shop-bug001`, 100% compatible)
- **Coverage Extraction**: 100% clean statement coverage across target services

> [!NOTE]
> `evidence_quality` is a backward-compatible field representing Spectrum Adequacy (Dimension A).
> It certifies that the test executions provide diverse and unpolluted coverage traces suitable for SBFL analysis.
> It does **not** signify that the defect was uniquely isolated at statement resolution; statement-level resolution is governed independently by **Localization Discrimination** (Dimension B).

### 4.2 Dimension B: Localization Discrimination
- **Discrimination Grade**: **LIMITED**
- **Highest Suspiciousness Score**: `1.0000`
- **Highest-Score Tie Group**: **15 statements** (`demo_shop/services/checkout_service.py:134-151`)
- **Unique Suspiciousness Scores**: 2 (`1.0000` and `0.8165`)
- **Defect Distinguishability**: Indistinguishable via spectrum contrast (unbreakable basic block)
- **Expected Rank**: **#8.0**
- **Expected Reciprocal Rank ($\text{MRR}_{expected}$)**: **`0.2212`**
- **Expected Top-1 Probability**: **`6.67%`** (1/15)
- **Expected Top-3 Probability**: **`20.00%`** (3/15)
- **Expected Top-5 Probability**: **`33.33%`** (5/15)

> [!IMPORTANT]
> The overall localization outcome is NOT described as "HIGH" merely because the execution count is sufficient.
> While Spectrum Adequacy is HIGH, Localization Discrimination is explicitly documented as **LIMITED** due to the 15-statement tie.

### 4.3 Ground Truth Evaluation Matrix

The evaluation denominator consists of the **53 executable statements** within the business services domain (`demo_shop/services/`).

| Metric Category | Deterministic Display | Tie-Aware Expected | Conservative (Worst-Case) |
| :--- | :---: | :---: | :---: |
| **Defect Rank** | **#1** | **#8.0** | **#15** |
| **Top-1** | **Yes** (Optimistic) | **6.67%** (Expected Prob) | **No** (Conservative) |
| **Top-3** | **Yes** (Optimistic) | **20.00%** (Expected Prob) | **No** (Conservative) |
| **Top-5** | **Yes** (Optimistic) | **33.33%** (Expected Prob) | **No** (Conservative) |
| **Reciprocal Rank (MRR)** | **`1.0000`** | **`0.2212`** | **`0.0667`** |
| **EXAM Score** | **`1.89%`** | **`15.09%`** | **`28.30%`** |
| **Dimension A: Spectrum Adequacy** | **HIGH** ($N_{fail}=2, N_{pass}=5$) | — | — |
| **Dimension B: Localization Discrimination** | **LIMITED** ($|T|=15$) | — | — |

---

## 5. Top Suspicious Statements: The 15-Statement Equivalence Class

```
========================================================================================================
Rank  File Path                               Line  Ochiai  ef (Fail)  ep (Pass)  Statement Rationale
========================================================================================================
 #1   demo_shop/services/checkout_service.py   134  1.0000      2          0      Root calculation (erroneous percentage formula)
 #2   demo_shop/services/checkout_service.py   135  1.0000      2          0      Validation conditional (if discount > subtotal)
 #3   demo_shop/services/checkout_service.py   136  1.0000      2          0      Logger error invocation
 #4   demo_shop/services/checkout_service.py   137  1.0000      2          0      Logger message argument
 #5   demo_shop/services/checkout_service.py   138  1.0000      2          0      Logger discount argument
 #6   demo_shop/services/checkout_service.py   139  1.0000      2          0      Logger subtotal argument
 #7   demo_shop/services/checkout_service.py   141  1.0000      2          0      Raise HTTPException
 #8   demo_shop/services/checkout_service.py   142  1.0000      2          0      HTTPException status_code argument
 #9   demo_shop/services/checkout_service.py   143  1.0000      2          0      HTTPException detail dictionary header
#10   demo_shop/services/checkout_service.py   144  1.0000      2          0      detail['error_code'] assignment
#11   demo_shop/services/checkout_service.py   146  1.0000      2          0      detail['message'] construction
#12   demo_shop/services/checkout_service.py   147  1.0000      2          0      detail message subtotal formatting
#13   demo_shop/services/checkout_service.py   149  1.0000      2          0      detail['discount_amount'] assignment
#14   demo_shop/services/checkout_service.py   150  1.0000      2          0      detail['subtotal'] assignment
#15   demo_shop/services/checkout_service.py   151  1.0000      2          0      detail['violated_invariant'] assignment
--------------------------------------------------------------------------------------------------------
#16   demo_shop/services/checkout_service.py   120  0.8165      2          1      Coupon validation call
#17   demo_shop/services/checkout_service.py   121  0.8165      2          1      Coupon validation argument
#18   demo_shop/services/checkout_service.py   123  0.8165      2          1      Coupon code extraction
#19   demo_shop/services/checkout_service.py   128  0.8165      2          1      BUG_MODE fixed_amount conditional
========================================================================================================
```

### Analysis of the 15-Statement Basic Block:
Lines 134 to 151 form an unbreakable straight-line basic block executed exclusively whenever BUG-001 triggers:
- **Line 134** is the **causal arithmetic error** (`discount_amount = (subtotal * coupon.discount_value) / Decimal("100.00")`).
- **Line 135** is the defensive ledger invariant check.
- **Lines 136-151** construct and raise the HTTP 500 exception.

Because all 15 statements execute unconditionally in every failure that traverses this branch, and execute in zero passing tests, every statement in this block receives an identical Ochiai coefficient of **1.0000**. Sorting line 134 before line 135 is an artifact of ascending line-number sorting, NOT algorithmic discrimination.

---

## 6. Single-Failure vs. Dual-Failure Evidence Calibration

To evaluate the evidence analyzer's calibration rubric:
1. **Single-Failure Benchmark ($N=6$, 1 Failing + 5 Passing)**:
   - Assigns **`EvidenceQualityGrade.MEDIUM`**.
   - Diagnostic note: *"MEDIUM: Single failure scenario observed (1 distinct failing test case). Passing contrast is strong (5 tests), but fault discrimination within the executed failure path is bounded. Multiple distinct failing scenarios are required for HIGH grade."*
2. **Dual-Failure Benchmark ($N=7$, 2 Distinct Failing + 5 Passing)**:
   - Assigns **`EvidenceQualityGrade.HIGH`**.
   - Diagnostic note: *"HIGH: Multiple distinct failing scenarios (2 distinct failing tests) and robust passing contrast (5 passing tests) on single revision."*

---

## 7. Threats to Validity

1. **Basic Block Equivalence**: Spectrum-based fault localization is fundamentally limited to execution frequency contrast. Straight-line blocks between an arithmetic error and exception raising cannot be untangled without semantic program analysis or value perturbation.
2. **Process-Wide Tracing**: In-process tracing via `sys.settrace` operates across the entire Python interpreter. While mitigated in benchmarks by sequential request scheduling, concurrent multi-tenant execution would intermingle statement coverage.
3. **Denominator Sensitivity**: EXAM score depends strictly on the scope of executable statements evaluated. Measuring against the 53 business service statements yields an expected EXAM score of **15.09%**, whereas measuring against all 1,200 application framework lines would artificially deflate the EXAM score to $< 1\%$. ReplaySmith explicitly uses the business domain denominator for research integrity.

### Rank #1 Source Context: `demo_shop/services/checkout_service.py:134`

```python
129:                 # BUGGY VARIANT:
130:                 # The developer erroneously treated the fixed discount numeric value as a percentage
131:                 # rate (e.g., 200% instead of a flat ₹200.00 reduction).
132:                 # This causes the discount to blow up, violating invoice ledger constraints and
133:                 # triggering an internal 500 error when finalizing the order.
134: >>>             discount_amount = (subtotal * coupon.discount_value) / Decimal("100.00")
135:                 if discount_amount > subtotal:
136:                     logger.error(
137:                         "BUG-001 TRIGGERED: Computed discount %s exceeds subtotal %s",
138:                         discount_amount,
139:                         subtotal,
```

---

## 8. Persisted Artifacts

The complete benchmark execution artifacts have been persisted for audit stability:

- **JSON Report**: `storage/benchmarks/localization/loc_demoshop_bug001_report.json`
- **Markdown Report**: `storage/benchmarks/localization/loc_demoshop_bug001_report.md`
- **Evaluation Metrics**: `storage/benchmarks/localization/loc_demoshop_bug001_metrics.json`
