# Benchmark Defect: BUG-001 (Coupon Calculation Defect)

**Identifier:** `BUG-001`  
**Classification:** Financial Calculation Error & Ledger Constraint Violation (HTTP 500)  
**Target Module:** `demo_shop.services.checkout_service.CheckoutService.process_checkout`  
**Activation Controller:** `BUG_MODE=enabled` (`DemoShopSettings.bug_mode = True`)  

---

## 1. Description and Motivation

In modern e-commerce systems, promotional discounts take multiple forms (percentage off versus fixed currency reduction). A classic defect occurs when a promotion rule engine confuses the unit of a fixed currency amount with a percentage discount rate.

In the ReplaySmith motivating scenario:
1. A customer adds a product worth **₹1,000.00**.
2. The customer applies a promotional coupon with code **`FLAT200`** (intended to provide a flat **₹200.00** discount).
3. The customer proceeds to checkout.
4. Instead of an invoice reflecting **₹800.00** (plus applicable tax), the checkout transaction crashes with **HTTP 500 Internal Server Error**, as the computed discount exceeds the entire cart value.

---

## 2. Buggy vs. Fixed Implementation

### Buggy Implementation (`BUG_MODE=enabled`)
```python
if settings.bug_mode and coupon.discount_type == "fixed_amount":
    # Defect: Fixed value 200 is treated as 200% instead of flat 200.00 currency units!
    discount_amount = (subtotal * coupon.discount_value) / Decimal("100.00")
    if discount_amount > subtotal:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=(
                f"Internal invoice calculation failure: computed discount {discount_amount} "
                f"exceeds cart subtotal {subtotal}. Financial ledger integrity violated."
            ),
        )
```

### Fixed Implementation (`BUG_MODE=disabled`)
```python
# Fixed: Proper polymorphic discount calculation based on coupon.discount_type
discount_amount = self.coupon_service.calculate_discount(coupon, subtotal)
# For fixed_amount, discount_amount = min(subtotal, coupon.discount_value) -> Decimal("200.00")
```

---

## 3. Behavioral Comparison on Motivating Scenario

| Dimension | Buggy Variant (`BUG_MODE=enabled`) | Fixed Variant (`BUG_MODE=disabled`) |
|---|---|---|
| Cart Subtotal | ₹1,000.00 | ₹1,000.00 |
| Applied Coupon | `FLAT200` (fixed ₹200.00) | `FLAT200` (fixed ₹200.00) |
| Computed Discount | **₹2,000.00** *(200% of subtotal)* | **₹200.00** *(flat deduction)* |
| Taxable Base | Negative *(Violates Invariant)* | **₹800.00** |
| Tax (5%) | N/A | **₹40.00** |
| Total Invoice | N/A | **₹840.00** |
| HTTP Status | **`500 Internal Server Error`** | **`201 Created`** |
| Order Created | **No** *(Transaction Rolled Back)* | **Yes** *(Order record stored)* |

---

## 4. ReplaySmith Research Evaluation Role

This defect establishes the foundational ground truth for ReplaySmith's algorithmic evaluation:

1. **Failure Preservation**: ReplayDD must minimize an initial 10-step noisy trace while preserving the exact HTTP 500 error on `/checkout`.
2. **Necessity Map Classification**:
   - `POST /auth/login`: Classified as **Setup** (required to authenticate, but state effect is prerequisite).
   - `POST /cart/items` (Product ₹1,000): Classified as **Setup** (establishes minimum purchase condition).
   - `POST /cart/apply-coupon` (`FLAT200`): Classified as **Trigger** (removing it makes checkout succeed).
   - `POST /checkout`: Classified as **Symptom** (terminal observation point).
3. **Passing Look-Alike Synthesis**:
   - The exact same workflow without the `apply-coupon` step executes cleanly, yielding a valid control test.
4. **Verified Code Repair**:
   - The localized patch replaces the incorrect rate division with `min(subtotal, coupon.discount_value)`.
