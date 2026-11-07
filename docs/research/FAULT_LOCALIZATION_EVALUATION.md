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

To establish contrast between failure-inducing and correct behavior, ReplaySmith evaluated **6 test execution runs** against the **identical application revision** inside an isolated Docker container (`replaysmith/demo-shop:latest` with `BUG_MODE=true` on port 8041):

### 3.1 Failing Test Execution ($N_f = 1$)
- **`exec_demoshop_bug001_fail`**: Synthesized minimal regression test reproducing the 5-interaction failure trace:
  1. `POST /api/v1/auth/login` (Alice authentication)
  2. `POST /api/v1/cart/items` (Keyboard ₹1000)
  3. `POST /api/v1/cart/items` (Desk mat ₹200 $\rightarrow$ subtotal ₹1200)
  4. `POST /api/v1/cart/apply-coupon` (Coupon `FLAT200`)
  5. `POST /api/v1/checkout` $\rightarrow$ **Fails with HTTP 500** ($H^*$)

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

## 4. Empirical Research Findings

The Fault Localization Engine ingested the 6 execution traces, validated strict single-revision consistency, aggregated line-level statement coverage, and ranked suspicious statements via the Ochiai coefficient.

### 4.1 Ground Truth Evaluation Metrics

| Metric | Target Goal | Empirical Result | Status |
| :--- | :--- | :--- | :--- |
| **Top-1 Accuracy** | $\ge 0.80$ | **1.00 (Yes)** | **PASSED** |
| **Top-3 Accuracy** | $\ge 0.90$ | **1.00 (Yes)** | **PASSED** |
| **Top-5 Accuracy** | $1.00$ | **1.00 (Yes)** | **PASSED** |
| **Mean Reciprocal Rank (MRR)** | $\ge 0.50$ | **1.0000** | **OPTIMAL** |
| **Best Defect Rank** | $\le 3$ | **#1** | **OPTIMAL** |
| **Evidence Quality Grade** | HIGH | **HIGH** | **PASSED** |
| **Test Diversity Score** | $\ge 0.70$ | **1.00** | **PASSED** |
| **Revision Comparability** | Strict Single Revision | **100% (6/6 Compatible)** | **PASSED** |

---

## 5. Top Suspicious Statements Ranking Table

```
========================================================================================================
Rank  File Path                               Line  Ochiai  ef (Fail)  ep (Pass)  Statement Rationale
========================================================================================================
 #1   demo_shop/services/checkout_service.py   134  1.0000      1          0      Exclusively executed in failing runs
 #2   demo_shop/services/checkout_service.py   135  1.0000      1          0      Exclusively executed in failing runs
 #3   demo_shop/services/checkout_service.py   136  1.0000      1          0      Exclusively executed in failing runs
 #4   demo_shop/services/checkout_service.py   137  1.0000      1          0      Exclusively executed in failing runs
 #5   demo_shop/services/checkout_service.py   138  1.0000      1          0      Exclusively executed in failing runs
 #6   demo_shop/services/checkout_service.py   139  1.0000      1          0      Exclusively executed in failing runs
 #7   demo_shop/services/checkout_service.py   141  1.0000      1          0      Exclusively executed in failing runs
 #8   demo_shop/services/checkout_service.py   142  1.0000      1          0      Exclusively executed in failing runs
 #9   demo_shop/services/checkout_service.py   143  1.0000      1          0      Exclusively executed in failing runs
#10   demo_shop/services/checkout_service.py   144  1.0000      1          0      Exclusively executed in failing runs
========================================================================================================
```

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

## 6. Persisted Artifacts

The complete benchmark execution artifacts have been persisted for audit stability:

- **JSON Report**: `storage/benchmarks/localization/loc_demoshop_bug001_report.json`
- **Markdown Report**: `storage/benchmarks/localization/loc_demoshop_bug001_report.md`
- **Evaluation Metrics**: `storage/benchmarks/localization/loc_demoshop_bug001_metrics.json`
