# ReplaySmith Reference E-Commerce Application (`demo-shop`)

**Reference Benchmark Application & Ground-Truth Failure Testbed**

---

## 1. Overview and Purpose

`demo-shop` is a standalone, realistic e-commerce web application engineered to serve as the **primary controlled benchmark target** for the ReplaySmith research platform.

> [!IMPORTANT]
> **Architectural Separation:** `demo-shop` is **not** the ReplaySmith product or core reduction engine. It is an independent, realistic target web application used to generate multi-step browser and API workflows, record real failure traces, and evaluate ReplaySmith's automated minimization (ReplayDD), causal classification (Necessity Map), and regression test synthesis.

---

## 2. Capabilities and Supported Workflows

The application models realistic, stateful e-commerce operations:

- **User Accounts & Authentication**: JWT-based authentication, PBKDF2 password hashing, customer and administrator roles.
- **Product Catalog & Stock Management**: Product browsing, inventory tracking, price snapshots.
- **Stateful Shopping Carts**: User-bound active carts, add/update/remove items, subtotal calculation.
- **Promotion & Discount Engine**: Percentage-based and fixed-amount coupons with minimum purchase rules and validity periods.
- **Transactional Checkout**: Atomic checkout locking inventory, computing subtotals, applying discounts, adding tax, creating orders, updating stock, and archiving carts within a single database transaction.
- **Order Lifecycle & History**: Customer order inspection with snapshot pricing.

---

## 3. Controlled Bug Benchmark Mode

The application includes an intentional, deterministic defect controller:

- `BUG_MODE=disabled` (Default): Executes standard, mathematically correct business logic.
- `BUG_MODE=enabled`: Activates **BUG-001** (Controlled Coupon Calculation Defect).

When `BUG_MODE=enabled`, the application introduces a calculation defect during checkout when applying fixed-amount coupons (such as `FLAT200`), producing an invalid invoice calculation and triggering a server-side ledger inconsistency exception (HTTP 500).

For full details, consult the [Bug Catalog](benchmarks/BUG_CATALOG.md) and [Benchmark Guide](benchmarks/README.md).

---

## 4. Local Setup and Installation

### 4.1 Prerequisites
- Python 3.11+
- Virtual environment tool (`venv`)
- SQLite (default) or PostgreSQL

### 4.2 Create and Activate Environment

**Windows (PowerShell):**
```powershell
cd demo-shop
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**Linux / macOS:**
```bash
cd demo-shop
python -m venv .venv
source .venv/bin/activate
```

### 4.3 Install Dependencies
```bash
pip install -e ".[dev]"
```

### 4.4 Seed Initial Deterministic Database
```bash
python scripts/reset_database.py --seed
```

### 4.5 Run the Server
```bash
# Clean / Fixed variant
uvicorn demo_shop.main:app --host 0.0.0.0 --port 8000 --reload

# Buggy benchmark variant
$env:BUG_MODE="true"; uvicorn demo_shop.main:app --host 0.0.0.0 --port 8000 --reload
```

Interactive Documentation:
- Swagger UI: `http://localhost:8000/docs`
- OpenAPI JSON: `http://localhost:8000/openapi.json`

---

## 5. Docker Execution

Build and run using Docker:

```bash
docker build -t replaysmith-demo-shop .
docker run -p 8000:8000 -e BUG_MODE=false replaysmith-demo-shop
```

---

## 6. Running Tests

Execute the automated integration test suite:

```bash
pytest -v
```
