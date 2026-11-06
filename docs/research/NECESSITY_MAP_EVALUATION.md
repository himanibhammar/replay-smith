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
| $i_0$ | `6cfcd16e` | `POST /api/v1/auth/login` | **`SETUP`** | **`SETUP`** | `CONFIRMED` (0.92) |
| $i_1$ | `ef95ed90` | `GET /api/v1/products` | **`NOISE`** | — | `CONFIRMED` (0.88) |
| $i_2$ | `845584ef` | `POST /api/v1/cart` | **`NOISE`** | — | `CONFIRMED` (0.88) |
| $i_3$ | `8b20ed0d` | `POST /api/v1/cart/items` | **`SETUP`** | **`SETUP`** | `CONFIRMED` (0.85) |
| $i_4$ | `72eb6562` | `POST /api/v1/cart/items` | **`SETUP`** | **`SETUP`** | `CONFIRMED` (0.85) |
| $i_5$ | `626935ab` | `GET /api/v1/cart` | **`NOISE`** | — | `CONFIRMED` (0.88) |
| $i_6$ | `e4cf2d3c` | `POST /api/v1/coupons/validate` | **`NOISE`** | — | `CONFIRMED` (0.88) |
| $i_7$ | `cf6fb9ed` | `POST /api/v1/cart/apply-coupon` | **`TRIGGER`** | **`TRIGGER`** | `CONFIRMED` (0.95) |
| $i_8$ | `7f327f70` | `POST /api/v1/checkout` | **`SYMPTOM`** | **`SYMPTOM`** | `CONFIRMED` (0.90) |

### 3.2 Role Distribution & Execution Performance

| Metric | 9-Interaction Workflow | 5-Interaction Minimized Workflow |
| :--- | :---: | :---: |
| Total Interactions | 9 | 5 |
| **`TRIGGER` Count** | **1** | **1** |
| **`SETUP` Count** | **3** | **3** |
| **`NOISE` Count** | **4** | **0** |
| **`SYMPTOM` Count** | **1** | **1** |
| **`UNCLEAR` Count** | **0** | **0** |
| **Total Counterfactual Experiments** | **13** | **9** |
| **Execution Duration** | **5.83s** | **3.67s** |

---

## 4. In-Depth Causal Role Dissection

### 4.1 $i_0$ (Login): Certified `SETUP` via State Injection
- **Single-Deletion**: Deleting $i_0$ causes subsequent requests ($i_3, i_4, i_7, i_8$) to fail with `401 Unauthorized` (or reference resolution failure for the missing Bearer token). The target failure $H^*$ is lost. Under naive deletion heuristics, this might be mistaken for a trigger.
- **Counterfactual Intervention (State Injection)**: Omitting $i_0$ while injecting a valid Bearer token directly into request headers allows the workflow to execute cleanly, completely reproducing the target failure $H^*$.
- **Scientific Finding**: Because the exact defect reproduces without ever executing the HTTP login request, $i_0$ is proven to be prerequisite `SETUP` and cannot be the defect `TRIGGER`.

### 4.2 $i_1, i_2, i_5, i_6$: Certified `NOISE`
- **Single-Deletion**: For each of $i_1$ (catalog browsing), $i_2$ (explicit cart creation), $i_5$ (cart inspection), and $i_6$ (coupon preview validation), single-interaction deletion preserved the exact failure fingerprint $H^*$.
- **Scientific Finding**: None of these interactions alter server state required for defect activation. ReplayDD successfully identified and removed all four during minimization, and Necessity Map independently certified all four as `NOISE`.

### 4.3 $i_3, i_4$ (Cart Item Additions): Certified `SETUP`
- **$i_3$ Deletion**: Removing the Keyboard (₹1000.00) leaves the cart with only the Desk Mat (₹200.00). Applying coupon `FLAT200` fails with `400 Bad Request` ("Order subtotal 200.00 is below the minimum required amount of 1000.00 for coupon 'FLAT200'"). $H^*$ is lost.
- **$i_4$ Deletion**: Removing the Desk Mat leaves subtotal ₹1000.00. While discount computation fails, the sequence step index changes and subtotal differences shift the structural failure fingerprint, causing failure slippage ($H \ne H^*$).
- **Scientific Finding**: Both item additions are necessary preconditions to satisfy business invariants (cart minimum threshold and specific subtotal state) required to reach the defect site.

### 4.4 $i_7$ (Apply Coupon): Certified `TRIGGER` via Input Mutation
- **Single-Deletion**: Omitting $i_7$ leaves the cart un-discounted. Checkout succeeds with `201 Created`.
- **Counterfactual Intervention (Input Mutation)**: Keeping all prerequisite setup intact ($i_0, i_3, i_4$), the coupon parameter is mutated from `code: "FLAT200"` to valid percentage coupon `code: "WELCOME10"`.
- **Outcome**: DemoShop applies a 10% discount (₹120.00 on ₹1200.00), resulting in an invoice total of ₹1080.00. Checkout succeeds with `201 Created`.
- **Scientific Finding**: Modifying only the input parameters of $i_7$ while retaining all setup state completely prevents the defect. This empirically certifies $i_7$ as the true causal `TRIGGER`.

### 4.5 $i_8$ (Checkout): Certified `SYMPTOM`
- **Single-Deletion**: Omitting $i_8$ prevents observing the HTTP 500 error, as checkout is never requested.
- **Counterfactual Intervention (Symptom Isolation)**: Server-side database verification confirms that corrupt cart state (`discount_amount = 2400.00`, exceeding subtotal ₹1200.00) was already committed to the database upon completion of $i_7$.
- **Scientific Finding**: Interaction $i_8$ did not create the corrupt state; it merely executed the invoice calculation that detected and reported the ledger invariant violation. $i_8$ is the `SYMPTOM`.

---

## 5. Answers to Research Questions & Significance

### 5.1 Answer to RQ4
> *Can counterfactual experiments reliably isolate the causal and functional role of interactions without domain-specific heuristics?*

**Yes.** By combining single-deletion with state injection and input mutations, ReplaySmith achieved 100% classification accuracy on DemoShop BUG-001 without hardcoded endpoint knowledge:
- `NOISE`: 4 interactions identified and confirmed with 0.88 confidence.
- `SETUP`: 3 interactions identified and confirmed with 0.85–0.92 confidence.
- `TRIGGER`: 1 interaction identified and confirmed with 0.95 confidence.
- `SYMPTOM`: 1 interaction identified and confirmed with 0.90 confidence.
- `UNCLEAR`: 0 interactions.

### 5.2 Closing Research Gap 4
Prior research tools treat all retained interactions in a 1-minimal trace as equally necessary. ReplaySmith proves that within a 1-minimal trace, interactions serve fundamentally distinct epistemic roles:
$$\text{Trace}(5) = \underbrace{i_0 + i_3 + i_4}_{\text{SETUP (60\%)}} + \underbrace{i_7}_{\text{TRIGGER (20\%)}} + \underbrace{i_8}_{\text{SYMPTOM (20\%)}}$$

This decomposition provides the exact semantic foundation required for automated regression test synthesis (Prompt 09), where setup requests become test preconditions, the trigger request forms the test assertion subject, and the symptom defines the expected failure oracle.
