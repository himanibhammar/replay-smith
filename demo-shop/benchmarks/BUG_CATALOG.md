# ReplaySmith Reference Benchmark Bug Catalog

This catalog outlines the controlled benchmark defects designed for the `demo-shop` reference e-commerce application. These defects provide ground-truth targets for evaluating ReplaySmith's core algorithmic capabilities: **Automated HAR/API Workflow Ingestion**, **ReplayDD Trace Minimization**, **Necessity Map & Counterfactual Analysis**, and **Verified Automated Code Repair**.

---

## Catalog Summary Matrix

| Bug ID | Title | Category | Status | Primary Endpoint(s) |
|---|---|---|---|---|
| **BUG-001** | Fixed Coupon Discount Rate Conversion Error | Ledger Inconsistency | **Active (Implemented)** | `POST /checkout` |
| **BUG-002** | Cart Item State Desynchronization | State Dependency | *Planned* | `POST /cart/items`, `PATCH /cart/items/{id}` |
| **BUG-003** | Token Invalidation on User Profile Email Update | Auth Invalidation | *Planned* | `PATCH /auth/profile`, `GET /auth/me` |
| **BUG-004** | Inventory Race Condition on Last Available Item | Race Condition | *Planned* | `POST /checkout` |
| **BUG-005** | Missing Optional Shipping Notes Parameter Drop | Missing Parameter | *Planned* | `POST /checkout` |
| **BUG-006** | Quantity String-to-Integer Type Coercion Crash | Type Coercion | *Planned* | `POST /cart/items` |
| **BUG-007** | Stale Product Price Cache During Active Session | Stale Cache | *Planned* | `GET /cart`, `POST /checkout` |
| **BUG-008** | Zero-Subtotal Promotional Coupon Division by Zero | Boundary Condition | *Planned* | `POST /cart/apply-coupon` |
| **BUG-009** | Dynamic Cart Session ID Rebinding Mismatch | Dynamic ID Mismatch | *Planned* | `POST /checkout` |
| **BUG-010** | Non-Idempotent Duplicate Order Submission | Double Submit | *Planned* | `POST /checkout` |

---

## Detailed Defect Specifications

### BUG-001: Fixed Coupon Discount Rate Conversion Error (Implemented)
- **Classification:** Financial Ledger Inconsistency & Ledger Invariant Violation.
- **Affected Endpoint:** `POST /checkout` (orchestrated via `POST /cart/apply-coupon`).
- **Activation Controller:** `BUG_MODE=enabled` (`DemoShopSettings.bug_mode = True`).
- **Description:** A promotional fixed-discount coupon (`FLAT200`, flat ₹200.00 off) is erroneously interpreted as a percentage discount rate (200%), causing computed discount to exceed cart subtotal and triggering an unhandled HTTP 500 financial ledger exception.
- **Trigger Condition:** Applying fixed-amount coupon `FLAT200` to a cart where subtotal >= ₹1,000.00 and checking out.
- **Expected Behavior:** Subtotal ₹1,200.00 minus flat discount ₹200.00 leaves ₹1,000.00 taxable base; 5% tax (₹50.00) yields total ₹1,050.00 and returns `HTTP 201 Created`.
- **Actual Behavior (Buggy):** Computed discount evaluates to `(1200 * 200) / 100` = ₹2,400.00. Exceeds subtotal, throwing `HTTP 500 Internal Server Error`.
- **ReplaySmith Research Value:** Serves as the primary motivating scenario.
- **ReplayDD Challenge:** Trace contains 10 steps (login, browse, initialize cart, add primary item, add accessory, inspect cart, validate coupon, apply coupon, checkout, query order). Minimizer must reduce to 1-minimal subset `[Login, CartInit, AddProduct, ApplyCoupon, Checkout]`, isolating noise steps (`Browse`, `AddAccessory`, `InspectCart`, `ValidateCoupon`).
- **Necessity Map Challenge:** Must classify `ApplyCoupon` as **Trigger**, `AddProduct` as **Setup**, and synthesize the Passing Look-Alike (identical trace without `ApplyCoupon`), proving that the failure is counterfactually coupon-dependent.

---

### BUG-002: Cart Item State Desynchronization Across Session Tabs
- **Classification:** Stateful Entity Dependency & Cache Desynchronization.
- **Affected Endpoints:** `POST /cart/items`, `PATCH /cart/items/{id}`, `POST /checkout`.
- **Description:** When an item quantity is updated in one client context, the cached cart version tag is not incremented, leading to a state divergence where checkout computes prices using obsolete quantities.
- **Trigger Condition:** Multi-step workflow involving overlapping cart item updates prior to checkout.
- **Expected Behavior:** Cart subtotal reflects the latest quantity; checkout charges the exact current state.
- **Actual Behavior (Buggy):** Database transaction executes with stale item snapshot, causing `HTTP 409 Conflict` or mismatched ledger total.
- **ReplaySmith Research Value:** Evaluates temporal state tracking across asynchronous event logs.
- **ReplayDD Challenge:** Distinguishing true sequential ordering dependencies from independent item updates.
- **Necessity Map Challenge:** Identifying the specific intermediate PATCH operation that invalidates the checkout precondition.

---

### BUG-003: Session Invalidation on Profile Email Update
- **Classification:** Authentication Token Invalidation.
- **Affected Endpoints:** `PATCH /auth/profile`, `GET /auth/me`, `POST /checkout`.
- **Description:** Updating the user profile email revokes or invalidates existing JWT claims without issuing a refreshed token or warning downstream API clients.
- **Trigger Condition:** User updates profile email midway through a multi-step purchase workflow, then attempts checkout with the existing Bearer token.
- **Expected Behavior:** The active session either continues valid until expiration or transparently handles token refreshment.
- **Actual Behavior (Buggy):** Subsequent `/checkout` returns `HTTP 401 Unauthorized`, aborting the customer purchase.
- **ReplaySmith Research Value:** Tests ReplaySmith's dynamic authentication token rebinding and session-dependency inference.
- **ReplayDD Challenge:** Isolating the profile update as the causal trigger of the subsequent auth failure rather than checkout itself.
- **Necessity Map Challenge:** Recognizing that the failure is auth-related rather than order/cart-related.

---

### BUG-004: Inventory Race Condition on Last Available Item
- **Classification:** Concurrency & Non-Atomic Resource Allocation.
- **Affected Endpoint:** `POST /checkout`.
- **Description:** Simultaneous checkout requests for a product with remaining stock quantity = 1 execute concurrent reads before decrementing stock, causing inventory to become negative (-1).
- **Trigger Condition:** Two concurrent checkout requests targeting the last stock unit without `SELECT ... FOR UPDATE` row locks.
- **Expected Behavior:** Exactly one request succeeds with `HTTP 201 Created`; the second request receives `HTTP 400 Bad Request` ("Insufficient stock").
- **Actual Behavior (Buggy):** Both checkouts succeed, creating two finalized orders for one physical item and driving stock to -1.
- **ReplaySmith Research Value:** Benchmarks ReplaySmith's ability to handle multi-client interleaving and non-deterministic concurrency bugs.
- **ReplayDD Challenge:** Requires interleaving minimization across parallel request streams.
- **Necessity Map Challenge:** Explaining why an identical request succeeds in isolation but fails under interleaving.

---

### BUG-005: Missing Optional Parameter Drop in Order Payload
- **Classification:** Request Schema / Serialization Parameter Dropping.
- **Affected Endpoint:** `POST /checkout`.
- **Description:** Optional shipping delivery instructions or apartment suite numbers are dropped during JSON serialization between the API gateway and the checkout service, causing invoice generation to reject empty string fields.
- **Trigger Condition:** Checkout request containing optional shipping metadata.
- **Expected Behavior:** Order accepted with or without delivery instructions (`HTTP 201 Created`).
- **Actual Behavior (Buggy):** `HTTP 422 Unprocessable Entity` or `HTTP 500 KeyNotFound` on nested dictionary access.
- **ReplaySmith Research Value:** Tests ReplaySmith's request body fuzzing and schema delta inference.
- **ReplayDD Challenge:** Reducing multi-attribute JSON bodies to the exact triggering key-value pair.
- **Necessity Map Challenge:** Attribute-level sensitivity analysis.

---

### BUG-006: Quantity String-to-Integer Type Coercion Failure
- **Classification:** Type Coercion & Weak Typing Failure.
- **Affected Endpoint:** `POST /cart/items`.
- **Description:** When quantity is passed as a string representation of an integer (`"1"` instead of `1`), an unhandled concatenation error occurs during total price computation (`"1000" * "1"`), crashing the route handler.
- **Trigger Condition:** Browser client submitting form data where quantity is string-typed.
- **Expected Behavior:** Implicit or explicit coercion to integer with valid subtotal calculation.
- **Actual Behavior (Buggy):** `HTTP 500 TypeError: can't multiply sequence by non-int of type 'Decimal'`.
- **ReplaySmith Research Value:** Tests HAR-to-API translation robustness and variable type synthesis.
- **ReplayDD Challenge:** Isolating payload-level format variations.
- **Necessity Map Challenge:** Differentiating semantic bugs from serialization errors.

---

### BUG-007: Stale Product Price Cache During Active Cart Session
- **Classification:** Cache Invalidation & Temporal State Inconsistency.
- **Affected Endpoints:** `PATCH /products/{id}`, `POST /checkout`.
- **Description:** When an administrator updates a product's price, active user shopping carts retain the pre-update cached price until checkout, where an unhandled integrity check detects price discrepancy and crashes.
- **Trigger Condition:** Product price updated while customer cart is in `active` state.
- **Expected Behavior:** Cart price either auto-syncs or prompts user with price change notification (`HTTP 200/409`).
- **Actual Behavior (Buggy):** Checkout fails with unhandled `HTTP 500 PriceMismatchIntegrityError`.
- **ReplaySmith Research Value:** Evaluates cross-session causal tracking between admin actions and user sessions.
- **ReplayDD Challenge:** Correlating an administrative background API call with a user session failure.
- **Necessity Map Challenge:** Multi-actor necessity mapping.

---

### BUG-008: Zero-Subtotal Boundary Condition with 100% Promotional Discount
- **Classification:** Numerical Boundary Condition & Division by Zero.
- **Affected Endpoint:** `POST /checkout`.
- **Description:** Applying a 100% discount promotional coupon reduces the taxable base to exactly ₹0.00. The tax computation module attempts to divide by subtotal to record effective tax percentage, resulting in `ZeroDivisionError`.
- **Trigger Condition:** Subtotal equals discount value (net taxable base = 0.00).
- **Expected Behavior:** Zero-total order processed cleanly with zero tax and `HTTP 201 Created`.
- **Actual Behavior (Buggy):** `HTTP 500 Internal Server Error (ZeroDivisionError: division by zero)`.
- **ReplaySmith Research Value:** Tests arithmetic boundary exploration and automated test synthesis.
- **ReplayDD Challenge:** Minimal input reduction to boundary value.
- **Necessity Map Challenge:** Distinguishing zero-value boundary behavior from general discount calculations.

---

### BUG-009: Dynamic Idempotency Key Replay Mismatch
- **Classification:** Dynamic Identifier Mismatch & Replay Sensitivity.
- **Affected Endpoint:** `POST /checkout`.
- **Description:** Checkout endpoint expects a dynamic, client-generated `Idempotency-Key` header. When replaying a recorded workflow without rebinding the key, the server treats the request as a duplicate and rejects it.
- **Trigger Condition:** Naive replay of identical raw HTTP request trace without dynamic key extraction.
- **Expected Behavior:** Replay engine extracts and generates fresh UUID for each replay attempt.
- **Actual Behavior (Buggy):** Replay fails with `HTTP 409 Conflict: Replay of finalized idempotent transaction`.
- **ReplaySmith Research Value:** Directly benchmarks ReplaySmith's dynamic ID inference and rebinding engine.
- **ReplayDD Challenge:** Requires dynamic variable synthesis during reduction iterations.
- **Necessity Map Challenge:** Disentangling header dependencies from payload dependencies.

---

### BUG-010: Non-Idempotent Duplicate Order Submission
- **Classification:** Double Submission & Transaction Lock Failure.
- **Affected Endpoint:** `POST /checkout`.
- **Description:** Submitting the checkout request twice within a short millisecond window (e.g., rapid double-click) generates two duplicate orders from the same cart because the cart status update occurs after order insertion rather than atomically before.
- **Trigger Condition:** Two identical POST requests delivered in immediate succession.
- **Expected Behavior:** First request creates order; second request returns cached order or `HTTP 400 Already Processed`.
- **Actual Behavior (Buggy):** Two distinct order records created, customer charged twice, stock decremented twice.
- **ReplaySmith Research Value:** Benchmarks idempotency verification and race-condition regression test synthesis.
- **ReplayDD Challenge:** Delta-debugging on request timing and repetition intervals.
- **Necessity Map Challenge:** Determining whether the second request is a symptom or an independent failure.
