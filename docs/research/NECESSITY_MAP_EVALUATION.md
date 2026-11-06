# Necessity Map: Empirical Benchmark Evaluation and Causal Role Analysis

## 1. Executive Summary

This document presents the empirical research evaluation of **Necessity Map**, ReplaySmith's counterfactual interaction role classification engine, on the **DemoShop BUG-001** benchmark (coupon calculation failure).

The evaluation rigorously investigates:
1. **Research Question RQ4**: How accurately can controlled counterfactual interventions (single deletion, state injection, trigger isolation, symptom identification) classify the causal and functional role of each interaction in a failing workflow?
2. **Research Gap 4**: Traditional delta debugging ($ddmin$ and ReplayDD) produces a 1-minimal workflow subset, but fails to distinguish between prerequisite state setup, defect activation triggers, and terminal symptom observation points. Can counterfactual experimentation bridge this gap?
3. **Trace Minimality vs. Necessity Synergy**: Does Necessity Map confirm that a ReplayDD 1-minimal workflow contains zero noise interactions while preserving full causal explainability?

---

## 2. Experimental Setup & Benchmark Defect (BUG-001)

### 2.1 Motivating Workflow Trace
The evaluation uses the standard reference e-commerce trace from `demoshop_coupon_benchmark.har`, containing 9 sequential HTTP interactions:

| Step | Method & Endpoint | Intent & Recorded Payload |
| :---: | :--- | :--- |
| $i_0$ | `POST /api/v1/auth/login` | Authenticates user `alice`, producing JWT Bearer token |
| $i_1$ | `GET /api/v1/products` | Browses product catalog (returns 5 items) |
| $i_2$ | `POST /api/v1/cart` | Explicitly creates new cart ID |
| $i_3$ | `POST /api/v1/cart/items` | Adds Mechanical Keyboard (₹1000.00) to cart |
| $i_4$ | `POST /api/v1/cart/items` | Adds Desk Mat (₹200.00), bringing subtotal to ₹1200.00 |
| $i_5$ | `GET /api/v1/cart` | Inspects current cart items and totals |
| $i_6$ | `POST /api/v1/coupons/validate` | Validates coupon `FLAT200` against cart |
| $i_7$ | `POST /api/v1/cart/apply-coupon` | Applies coupon `FLAT200` (`code: "FLAT200"`) |
| $i_8$ | `POST /api/v1/checkout` | Submits checkout for order finalization |

### 2.2 Target Defect Mechanism & Structural Fingerprint
In `BUG_MODE=True`, DemoShop treats fixed-amount coupon `FLAT200` as a percentage rate (200%), computing:
$$\text{discount} = \frac{1200.00 \times 200.00}{100.00} = 2400.00$$

Because $2400.00 > 1200.00$, invoice ledger integrity is violated, and `/api/v1/checkout` raises an HTTP 500 error:
$$\mathbf{H^*} = \mathbf{\text{d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3}}$$

---

## 3. Empirical Results: 9-Step Trace vs. 5-Step Minimized Trace

The evaluation was executed using the automated benchmark runner [`apps/backend/tests/test_necessity_demoshop_benchmark.py`](file:///d:/data/vs%20code/replay-smith/apps/backend/tests/test_necessity_demoshop_benchmark.py).

### 3.1 Comparative Role Classification Table

| Step | Interaction | Method & Endpoint | 9-Step Raw Role | 5-Step Minimized Role | Status & Confidence |
| :---: | :---: | :--- | :---: | :---: | :---: |
| $i_0$ | `1460f37b` | `POST /api/v1/auth/login` | **`SETUP`** | **`SETUP`** | `CONFIRMED` (0.94) |
| $i_1$ | `edbf4c3a` | `GET /api/v1/products` | **`NOISE`** | — | `CONFIRMED` (0.88) |
| $i_2$ | `b4068890` | `POST /api/v1/cart` | **`NOISE`** | — | `CONFIRMED` (0.88) |
| $i_3$ | `5f230dc7` | `POST /api/v1/cart/items` | **`SETUP`** | **`SETUP`** | `PROVISIONAL` (0.60) |
| $i_4$ | `cc25998b` | `POST /api/v1/cart/items` | **`SETUP`** | **`SETUP`** | `PROVISIONAL` (0.60) |
| $i_5$ | `f134db4a` | `GET /api/v1/cart` | **`NOISE`** | — | `CONFIRMED` (0.88) |
| $i_6$ | `9acd295e` | `POST /api/v1/coupons/validate` | **`NOISE`** | — | `CONFIRMED` (0.88) |
| $i_7$ | `dfde5862` | `POST /api/v1/cart/apply-coupon` | **`TRIGGER`** | **`TRIGGER`** | `CONFIRMED` (0.95) |
| $i_8$ | `b7580b58` | `POST /api/v1/checkout` | **`UNCLEAR`** | **`UNCLEAR`** | `INCONCLUSIVE` (0.40) [Secondary: `SYMPTOM`] |

### 3.2 Role Distribution & Execution Performance

| Metric | 9-Interaction Workflow | 5-Interaction Minimized Workflow |
| :--- | :---: | :---: |
| Total Interactions | 9 | 5 |
| **`TRIGGER` Count** | **1** | **1** |
| **`SETUP` Count** | **3** (1 Confirmed, 2 Provisional) | **3** (1 Confirmed, 2 Provisional) |
| **`NOISE` Count** | **4** | **0** |
| **`SYMPTOM` Count (Primary)** | **0** | **0** |
| **`UNCLEAR` Count** | **1** ($i_8$) | **1** ($i_8$) |
| **Total Counterfactual Experiments** | **13** | **9** |
| **Execution Duration** | **5.79s** | **3.61s** |

---

## 4. Experiment Inventory

### 4.1 9-Step Full Workflow Campaign (13 Experiments)

| Exp ID | Experiment Type | Target Interaction | Target Reproduced? | Observed Fingerprint | Validity | Outcome Description |
| :--- | :--- | :--- | :---: | :--- | :--- | :--- |
| `exp-base` | `BASELINE_REPRODUCTION` | Workflow Base | **True** | `d5e46f99564b...` ($H^*$) | `VALID` | Baseline unmodified reproduction verifies $H^*$. |
| `exp-del-0` | `SINGLE_DELETION` | $i_0$ (Login) | **False** | `89ebe056b813...` | `VALID` | 401 Unauthorized at cart items; $H^*$ lost. |
| `exp-del-1` | `SINGLE_DELETION` | $i_1$ (Products) | **True** | `d5e46f99564b...` ($H^*$) | `VALID` | Browsing omitted; exact $H^*$ preserved (`NOISE`). |
| `exp-del-2` | `SINGLE_DELETION` | $i_2$ (Cart) | **True** | `d5e46f99564b...` ($H^*$) | `VALID` | Redundant cart creation omitted; $H^*$ preserved (`NOISE`). |
| `exp-del-3` | `SINGLE_DELETION` | $i_3$ (Keyboard) | **False** | `5130b563bf87...` | `VALID` | Subtotal ₹200 < ₹1000 threshold; 400 Bad Request at coupon. |
| `exp-del-4` | `SINGLE_DELETION` | $i_4$ (Desk Mat) | **False** | `caba98273aa1...` | `VALID` | Subtotal ₹1000 shifts step index; failure slippage. |
| `exp-del-5` | `SINGLE_DELETION` | $i_5$ (Get Cart) | **True** | `d5e46f99564b...` ($H^*$) | `VALID` | Inspection query omitted; exact $H^*$ preserved (`NOISE`). |
| `exp-del-6` | `SINGLE_DELETION` | $i_6$ (Validate) | **True** | `d5e46f99564b...` ($H^*$) | `VALID` | Preview validation omitted; exact $H^*$ preserved (`NOISE`). |
| `exp-del-7` | `SINGLE_DELETION` | $i_7$ (Apply) | **False** | `None` (201 Created) | `VALID` | Un-discounted checkout succeeds; $H^*$ prevented. |
| `exp-del-8` | `SINGLE_DELETION` | $i_8$ (Checkout) | **False** | `None` | `VALID` | Checkout request omitted; HTTP 500 unobserved. |
| `exp-inj-0` | `STATE_INJECTION` | $i_0$ (Login) | **True** | `d5e46f99564b...` ($H^*$) | `VALID` | Bearer token injected; exact $H^*$ reproduced without login request. |
| `exp-mut-7` | `TRIGGER_ISOLATION` | $i_7$ (Apply) | **False** | `None` (201 Created) | `VALID` | `code: WELCOME10` applies 10% discount; checkout succeeds. |
| `exp-sym-8` | `SYMPTOM_IDENTIFICATION` | $i_8$ (Checkout) | **True** | `d5e46f99564b...` ($H^*$) | `VALID` | Checkout manifests $H^*$ but executes faulty calculation. |

### 4.2 5-Step Minimized Workflow Campaign (9 Experiments)

| Exp ID | Experiment Type | Target Interaction | Target Reproduced? | Observed Fingerprint | Validity | Outcome Description |
| :--- | :--- | :--- | :---: | :--- | :--- | :--- |
| `exp-base` | `BASELINE_REPRODUCTION` | Minimized Trace | **True** | `d5e46f99564b...` ($H^*$) | `VALID` | Minimized trace $[i_0, i_3, i_4, i_7, i_8]$ reproduces $H^*$. |
| `exp-del-0` | `SINGLE_DELETION` | $i_0$ (Login) | **False** | `89ebe056b813...` | `VALID` | Omission causes 401 Unauthorized; $H^*$ lost. |
| `exp-del-3` | `SINGLE_DELETION` | $i_3$ (Keyboard) | **False** | `5130b563bf87...` | `VALID` | Omission violates coupon min purchase; $H^*$ lost. |
| `exp-del-4` | `SINGLE_DELETION` | $i_4$ (Desk Mat) | **False** | `caba98273aa1...` | `VALID` | Omission causes failure slippage; $H^*$ lost. |
| `exp-del-7` | `SINGLE_DELETION` | $i_7$ (Apply) | **False** | `None` (201 Created) | `VALID` | Checkout succeeds without coupon; $H^*$ lost. |
| `exp-del-8` | `SINGLE_DELETION` | $i_8$ (Checkout) | **False** | `None` | `VALID` | Checkout omitted; failure unobserved. |
| `exp-inj-0` | `STATE_INJECTION` | $i_0$ (Login) | **True** | `d5e46f99564b...` ($H^*$) | `VALID` | State injection restores $H^*$ (`CONFIRMED SETUP`). |
| `exp-mut-7` | `TRIGGER_ISOLATION` | $i_7$ (Apply) | **False** | `None` (201 Created) | `VALID` | `WELCOME10` mutation eliminates defect (`CONFIRMED TRIGGER`). |
| `exp-sym-8` | `SYMPTOM_IDENTIFICATION` | $i_8$ (Checkout) | **True** | `d5e46f99564b...` ($H^*$) | `VALID` | Defect execution site ambiguity (`UNCLEAR [SYMPTOM]`). |

---

## 5. In-Depth Causal Role Dissection

### 5.1 $i_0$ (Login): Certified `SETUP` via State Injection
- **Single-Deletion**: Deleting $i_0$ causes subsequent requests ($i_3, i_4, i_7, i_8$) to fail with `401 Unauthorized` (or reference resolution failure for the missing Bearer token). The target failure $H^*$ is lost. Under naive deletion heuristics, this might be mistaken for a trigger.
- **Counterfactual Intervention (State Injection)**: Omitting $i_0$ while injecting a valid Bearer token directly into request headers allows the workflow to execute cleanly, completely reproducing the target failure $H^*$.
- **Scientific Finding**: Because the exact defect reproduces without ever executing the HTTP login request, $i_0$ is proven to be prerequisite `SETUP` and cannot be the defect `TRIGGER`. Classification status: `CONFIRMED` (confidence: 0.94).

### 5.2 $i_1, i_2, i_5, i_6$: Certified `NOISE`
- **Single-Deletion**: For each of $i_1$ (catalog browsing), $i_2$ (explicit cart creation), $i_5$ (cart inspection), and $i_6$ (coupon preview validation), single-interaction deletion preserved the exact failure fingerprint $H^*$.
- **Scientific Finding**: None of these interactions alter server state required for defect activation. ReplayDD successfully identified and removed all four during minimization, and Necessity Map independently certified all four as `NOISE`. Classification status: `CONFIRMED` (confidence: 0.88).

### 5.3 $i_3, i_4$ (Cart Item Additions): `PROVISIONAL SETUP`
- **$i_3$ Deletion**: Removing the Keyboard (₹1000.00) leaves the cart with only the Desk Mat (₹200.00). Applying coupon `FLAT200` fails with `400 Bad Request` ("Order subtotal 200.00 is below the minimum required amount of 1000.00 for coupon 'FLAT200'"). $H^*$ is lost.
- **$i_4$ Deletion**: Removing the Desk Mat leaves subtotal ₹1000.00. While discount computation fails, the sequence step index changes and subtotal differences shift the structural failure fingerprint, causing failure slippage ($H \ne H^*$).
- **Scientific Finding**: Both item additions are necessary preconditions to satisfy business invariants (cart minimum threshold and specific subtotal state) required to reach the defect site. However, because direct state injection (pre-seeding database cart state without executing HTTP add-to-cart requests) was not performed, their classification is rigorously bounded to `PROVISIONAL SETUP` (confidence: 0.60, capped at $\le 0.65$).

### 5.4 $i_7$ (Apply Coupon): Certified `TRIGGER` via Input Mutation
- **Single-Deletion**: Omitting $i_7$ leaves the cart un-discounted. Checkout succeeds with `201 Created`.
- **Counterfactual Intervention (Controlled Valid Input Mutation)**: Keeping all prerequisite setup intact ($i_0, i_3, i_4$), the coupon parameter is mutated from `code: "FLAT200"` to valid percentage coupon `code: "WELCOME10"`.
- **Validation of Alternative Coupon**:
  1. `WELCOME10` is an active, valid seed coupon (10% discount, ₹500 minimum purchase, ₹500 maximum discount).
  2. For the ₹1200.00 cart, `WELCOME10` passes validation and applies a ₹120.00 discount.
  3. Authentication, cart items, and user session are completely preserved.
  4. Only the coupon code input parameter is altered.
  5. Checkout succeeds with `201 Created` (total ₹1080.00), preventing target failure $H^*$.
  6. Reintroducing original input `FLAT200` restores the exact target failure fingerprint $H^*$ (`d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3`).
- **Contrast with Invalid Mutation**: If an invalid coupon (`INVALID_CODE`) is tested, `apply_coupon` returns `400 Bad Request`, failing the interaction rather than isolating the parameter. Only a controlled valid alternative proves trigger isolation. Classification status: `CONFIRMED TRIGGER` (confidence: 0.95).

### 5.5 $i_8$ (Checkout): `UNCLEAR` (Defect Execution Site & Epistemic Ambiguity)
- **Detailed Execution Path Audit**:
  - `apply_coupon` (`i7`) sets `cart.applied_coupon_code = "FLAT200"`. It does **not** compute discounts or write corrupt balance to the database. The database state remains completely healthy and valid.
  - `CheckoutService.process_checkout` (`i8`) executes the discount formula:
    $$\text{discount\_amount} = \frac{\text{subtotal} \times \text{coupon.discount\_value}}{100.00}$$
  - Lines 135–147 evaluate `if discount_amount > subtotal`, log `BUG-001 TRIGGERED: Computed discount 2400.00 exceeds subtotal 1200.00`, and raise `HTTPException(status_code=500, detail="Internal invoice calculation failure...")`.
- **Epistemic Distinction**:
  - Interaction $i_8$ is the **defect calculation and execution site**, not a passive observation query.
  - Because HTTP interface boundaries cannot decouple executing the invoice transaction from observing the HTTP 500 error, its causal role cannot be certified purely as a `SYMPTOM`.
  - Classifying checkout as `CONFIRMED SYMPTOM` would be scientifically false. Instead, Necessity Map classifies $i_8$ as `UNCLEAR` (status: `INCONCLUSIVE`, confidence: 0.40, secondary role: `SYMPTOM`), with explicit open questions documenting the execution/observation coupling.

---

## 6. Answers to Research Questions & Significance

### 6.1 Answer to RQ4
> *Can counterfactual experiments reliably isolate the causal and functional role of interactions without domain-specific heuristics?*

**Yes.** By combining single-deletion with state injection and input mutations, ReplaySmith rigorously isolated interaction roles on DemoShop BUG-001 without hardcoded endpoint knowledge:
- `TRIGGER`: 1 interaction ($i_7$) identified and confirmed with 0.95 confidence.
- `SETUP`: 3 interactions ($i_0$ confirmed with 0.94 confidence; $i_3, i_4$ provisional with 0.60 confidence).
- `NOISE`: 4 interactions ($i_1, i_2, i_5, i_6$) identified and confirmed with 0.88 confidence.
- `SYMPTOM`: 0 interactions as primary (1 interaction as secondary on $i_8$).
- `UNCLEAR`: 1 interaction ($i_8$, defect execution site / symptom observation ambiguity).

### 6.2 Honest Scientific Uncertainty as a Valid Research Finding
Prior approaches forced every interaction into a definitive category or assumed zero `UNCLEAR` as a success metric. ReplaySmith establishes that honest epistemic uncertainty is an essential property of scientific causality:
1. Prerequisite items without direct state injection remain `PROVISIONAL` rather than claiming unverified confirmation.
2. Defect execution sites that also surface errors remain `UNCLEAR` with dual attribution, accurately reflecting the abstraction limits of HTTP interfaces.

### 6.3 Closing Research Gap 4
Prior delta debugging tools treat all retained interactions in a 1-minimal trace as equally necessary. ReplaySmith proves that within a 1-minimal trace, interactions serve fundamentally distinct epistemic roles:
$$\text{Trace}(5) = \underbrace{i_0}_{\text{CONFIRMED SETUP}} + \underbrace{i_3 + i_4}_{\text{PROVISIONAL SETUP}} + \underbrace{i_7}_{\text{CONFIRMED TRIGGER}} + \underbrace{i_8}_{\text{UNCLEAR (Execution Site / Symptom)}}$$

This decomposition provides the exact semantic foundation required for automated regression test synthesis (Prompt 09), where setup requests become test preconditions, the trigger request forms the test assertion subject, and the symptom defines the expected failure oracle.

