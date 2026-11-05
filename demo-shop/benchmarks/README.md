# ReplaySmith Benchmark Suite

The `benchmarks` module inside `demo-shop` provides controlled, reproducible experimental targets designed specifically to evaluate the core scientific algorithms of **ReplaySmith**:

1. **HAR & API Trace Ingestion**: Dynamic endpoint mapping, header filtering, and multi-session correlation.
2. **Dynamic Value Extraction & Rebinding**: Extracting nonces, JWT bearer tokens, dynamic cart IDs, and order numbers across sequential dependent requests.
3. **ReplayDD Trace Minimization**: Isolating the 1-minimal failure-inducing subset of requests from noisy multi-step user interaction traces.
4. **Necessity Map & Counterfactual Synthesis**: Classifying steps into Setup, Trigger, Noise, and Symptom, and automatically generating passing look-alike control tests.
5. **Verified Automated Code Repair**: Localizing root defect lines in source code, generating candidates, and validating repairs against both failing and passing test oracles.

---

## Directory Structure

```text
benchmarks/
├── BUG_CATALOG.md          # Complete matrix of active and future benchmark defects (BUG-001 to BUG-010)
├── README.md               # This operational guide and research protocol
├── bugs/
│   └── BUG_001_COUPON_CALCULATION.md  # Ground-truth design, calculation invariants, and repair spec
└── workflows/
    └── failing_coupon_workflow.json    # Machine-readable 10-step dependent benchmark workflow fixture
```

---

## Ground-Truth Benchmark: BUG-001

`BUG-001` serves as the initial empirical benchmark:

- **Root Defect**: Promotional fixed-amount discount coupon (`FLAT200`, flat ₹200.00 deduction) is mathematically evaluated as a percentage rate (200%), causing computed discount to exceed cart subtotal and triggering an unhandled HTTP 500 financial ledger exception.
- **Controlled Activation**:
  - `BUG_MODE=enabled` (`DemoShopSettings.bug_mode = True`): Buggy variant active.
  - `BUG_MODE=disabled` (`DemoShopSettings.bug_mode = False`): Mathematically sound fixed variant active.

### Expected Workflow Comparison

| Step | Action | Endpoint | Buggy Mode (`BUG_MODE=1`) | Clean Mode (`BUG_MODE=0`) | Classification |
|---|---|---|---|---|---|
| 1 | Authenticate Alice | `POST /api/v1/auth/login` | 200 OK (Token extracted) | 200 OK (Token extracted) | **SETUP** |
| 2 | Browse Products | `GET /api/v1/products` | 200 OK | 200 OK | **NOISE** |
| 3 | Initialize Cart | `POST /api/v1/cart` | 200 OK (Cart ID: 1) | 200 OK (Cart ID: 1) | **SETUP** |
| 4 | Add Keyboard (₹1,000) | `POST /api/v1/cart/items` | 200 OK | 200 OK | **SETUP** |
| 5 | Add Mousepad (₹200) | `POST /api/v1/cart/items` | 200 OK | 200 OK | **NOISE** |
| 6 | Inspect Cart | `GET /api/v1/cart` | 200 OK (Subtotal: ₹1,200) | 200 OK (Subtotal: ₹1,200) | **NOISE** |
| 7 | Validate Coupon | `POST /api/v1/coupons/validate` | 200 OK | 200 OK | **NOISE** |
| 8 | Apply Coupon `FLAT200` | `POST /api/v1/cart/apply-coupon` | 200 OK | 200 OK | **TRIGGER** |
| 9 | Execute Checkout | `POST /api/v1/checkout` | **500 Internal Server Error** | **201 Created** | **SYMPTOM** |
| 10 | Query Order Confirmation | `GET /api/v1/orders/{id}` | *Unreachable* | **200 OK** | **ORACLE** |

---

## Running the Benchmark Experiment

### 1. Reset Database to Clean State
```bash
python demo-shop/scripts/reset_database.py --yes
```

### 2. Verify Benchmark via Automated Test Suite
Run the dedicated benchmark verification suite:
```bash
pytest demo-shop/tests/test_bug_benchmark.py -v
```

This verifies:
1. `test_benchmark_workflow_fixture_validity`: Validates the structure and JSON schema of `failing_coupon_workflow.json`.
2. `test_motivating_workflow_clean_mode_succeeds`: Validates that with `bug_mode=False`, the full 10-step flow succeeds with HTTP 201 and total ₹1,050.00.
3. `test_motivating_workflow_bug_mode_fails`: Validates that with `bug_mode=True`, step 9 crashes deterministically with HTTP 500.
4. `test_passing_lookalike_in_bug_mode`: Validates counterfactual passing look-alike behavior (removing Step 8 makes the workflow succeed).

### 3. Launch Reference Server in Buggy or Clean Mode
```bash
# Clean mode
python demo-shop/scripts/run_demo.py --port 8000

# Buggy benchmark mode
python demo-shop/scripts/run_demo.py --port 8000 --bug-mode
```
